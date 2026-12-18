import asyncio
import json
import re

import httpx

from app.ai import tools
from app.ai.basic import direct
from app.ai.client import Clients
from app.ai.evidence import INSUFFICIENT, RULES, Answer, build_context, render
from app.ai.index import metadata
from app.ai.ranking import bm25, fuse, numeric_order, plain_content
from app.models import News
from app.repositories.news import public_news

FAILURES = (httpx.HTTPError, ValueError, TypeError, KeyError, IndexError, TimeoutError)


async def corpus(session, tool):
    statement = public_news().with_only_columns(
        News.id, News.category_id, News.title, News.content
    )
    order = (News.published_at.desc(), News.id.desc())
    if tool == "hot":
        order = (News.view_count.desc(), *order)
    result = await session.execute(
        statement.order_by(*order).limit(1000 if tool == "search" else 3)
    )
    rows = {r["id"]: dict(r) for r in result.mappings()}
    await session.rollback()
    return rows


async def search(client, query, rows):
    docs = {i: r["title"] + "。" + plain_content(r["content"]) for i, r in rows.items()}
    sparse = await asyncio.to_thread(bm25, query, docs)
    dense = []
    try:
        points = await client.dense(query)
        dense = [
            p["id"]
            for p in points
            if p["id"] in rows and p["payload"] == metadata(rows[p["id"]])
        ][:10]
    except FAILURES:
        pass
    ids = list(fuse(dense, sparse[:10]))[:8]
    return numeric_order(query, [rows[i] for i in ids])[:3]


def checked(point, sources):
    # 逐条核对来源、引文及数字，未核实的模型片段不发送给浏览器。
    render(Answer(points=[point]), sources)
    row = sources[point.source - 1]
    return point.text, {
        "id": str(row["id"]),
        "title": row["title"],
        "quote": " … ".join(point.quotes),
    }


async def generate(client, question, sources):
    raw = ""
    emitted = 0
    decoder = json.JSONDecoder()
    offset = None
    async for token in client.complete(
        RULES, {"question": question, "sources": sources}, stream=True
    ):
        raw += token
        if offset is None:
            if "[" not in raw:
                continue
            offset = raw.index("[") + 1
        while emitted < 3:
            while offset < len(raw) and raw[offset] in " \r\n\t,":
                offset += 1
            try:
                obj, end = decoder.raw_decode(raw, offset)
            except json.JSONDecodeError:
                break
            point = Answer.model_validate({"points": [obj]}).points[0]
            yield checked(point, sources)
            emitted += 1
            offset = end
    if len(Answer.model_validate_json(raw).points) != emitted:
        raise ValueError("回答未完成")


async def news(session, client, name, args, history):
    if name == "article":
        refs = next((t["sources"] for t in reversed(history) if t.get("sources")), [])
        if args.position > len(refs):
            return []
        nid = int(refs[args.position - 1]["id"])
        stmt = (
            public_news()
            .with_only_columns(News.id, News.title, News.content)
            .where(News.id == nid)
        )
        row = (await session.execute(stmt)).mappings().first()
        await session.rollback()
        return build_context([(0, row)]) if row else []
    rows = await corpus(session, name)
    ids = await search(client, args.query, rows) if name == "search" else list(rows)
    return build_context([(0, rows[i]) for i in ids])


def point(text, source=None):
    return "point", {"text": text, "source": source}


async def report(client, query, sources, summary):
    if sources and summary:
        yield "status", "正在核对原文"
        count = 0
        async for text, source in generate(client, query, sources):
            count += 1
            yield point(text, source)
        if count:
            return
    elif sources:
        for row in sources:
            yield point(
                row["title"],
                {
                    "id": str(row["id"]),
                    "title": row["title"],
                    "quote": row["content"].split("\n")[0][:240],
                },
            )
        return
    yield point(INSUFFICIENT)


async def offline(client, session, question, offset):
    if answer := direct(question, offset):
        yield point(answer)
        return
    if re.search("热点|热门", question):
        name = "hot"
    elif "最新" in question:
        name = "latest"
    elif re.search("报道|新闻|查找|搜索", question):
        name = "search"
    else:
        yield point("本地模型暂不可用。现在可以查站内新闻、问时间或做简单计算。")
        return
    yield "status", "正在查找站内报道"
    sources = await news(session, client, name, tools.Search(query=question), [])
    async for event in report(client, question, sources, False):
        yield event


STATUS = {
    "clock": "正在查询时间",
    "calculate": "正在计算",
    "search": "正在检索站内新闻",
    "hot": "正在读取热点榜",
    "latest": "正在查找最新报道",
    "article": "正在查看引用原文",
}


def required_news(question, history):
    """明确的榜单、引用序号和新闻请求不能走无证据的自由回答。"""
    text = question.strip(" ？?。！!")
    prefix = r"(?:请|帮我|给我|我想|推荐|今天|现在|最近|站内|有哪些|有什么|一下|的|看|查|三条)*"
    if re.fullmatch(prefix + r"(?:热门新闻|热点新闻|热点榜|热榜|热点|头条热点)", text):
        return "hot", tools.Args()
    if re.fullmatch(prefix + r"最新的?新闻", text):
        return "latest", tools.Args()
    if any(t.get("sources") for t in history):
        match = re.search(r"第([一二三123])(?:篇|条|个)", text)
        if match:
            return "article", tools.Article(
                position="一二三123".index(match[1]) % 3 + 1
            )
    if (
        history
        and history[-1].get("sources")
        and re.search(
            r"^(他们|她们|该项目|这个项目|它们|这篇|那篇|上述|文中|后续|然后呢|后来呢|还有哪些细节)",
            text,
        )
    ):
        return "article", tools.Article(position=1)
    if re.search(r"新闻|报道|资讯|热点榜|头条消息", text) and not re.search(
        r"除了|功能|你能|你会|你是|什么是|定义|是什么意思", text
    ):
        return "search", tools.Search(query=question)
    return None


async def run(
    client: Clients, session, question, history, offset=480, preferences=None
):
    if client is None or not client.settings.strata_key:
        async for event in offline(client, session, question, offset):
            yield event
        return
    yield "status", "正在思考"
    required = required_news(question, history)
    if required and required[0] != "search":
        name, args = required
        yield "status", STATUS[name]
        rows = await news(session, client, name, args, history)
        if name == "article":
            question = re.sub(r"第[一二三123](?:篇|条|个)", "这篇报道", question)
        async for event in report(client, question, rows, name == "article"):
            yield event
        return
    messages = tools.messages(question, history, preferences)
    schemas = tools.SCHEMAS
    if (
        re.search(r"\d", question)
        and re.search(r"工资|存多少|计算|[+×*/%÷]|乘以|除以", question)
        and not required
    ):
        schemas = [s for s in schemas if s["function"]["name"] == "calculate"]
        messages[0]["content"] = (
            "你是数学助手，必须调用 calculate 工具做每一步计算，百分数转为小数。每次只算一步，下一步使用工具实际返回值。最后用简短中文回答。"
        )
    if required:
        schemas = [s for s in schemas if s["function"]["name"] == "search"]
    allowed = {s["function"]["name"] for s in schemas}
    seen = set()
    for step in range(5):
        remaining = 6 - len(seen) if step < 4 else 0
        try:
            reply = await client.chat(messages, schemas if remaining else [])
        except (httpx.HTTPError, TimeoutError):
            if step:
                raise
            async for event in offline(client, session, question, offset):
                yield event
            return
        calls = reply.get("tool_calls")
        if not calls and required:
            yield "status", STATUS["search"]
            sources = await news(session, client, *required, history)
            async for event in report(client, question, sources, True):
                yield event
            return
        if not calls:
            text = (reply.get("content") or "").strip()
            if not text:
                raise ValueError("模型没有返回有效回答")
            yield point(text)
            return
        batch = tools.parse(calls, seen, remaining)
        if any(name not in allowed for _, name, _ in batch):
            raise ValueError("工具不在本轮范围内")
        messages.append({"role": "assistant", "content": "", "tool_calls": calls})
        refs = {}
        queries = []
        outputs = []
        for key, name, args in batch:
            yield "status", STATUS[name]
            if name in ("clock", "calculate"):
                value = tools.basic_result(args, offset, question)
                outputs.append(value)
            else:
                found = await news(session, client, name, args, history)
                for row in found:
                    refs[row["id"]] = row
                if name in ("article", "search"):
                    queries.append(args.query if name == "search" else question)
                value = json.dumps([r["title"] for r in found], ensure_ascii=False)
            messages.append({"role": "tool", "tool_call_id": key, "content": value})
        # 新闻调用进入有引文约束的生成流程，避免通用聊天通道输出未经校验的新闻。
        if refs or queries or any(name in ("hot", "latest") for _, name, _ in batch):
            sources = list(refs.values())[:6]
            for i, row in enumerate(sources, 1):
                row["source"] = i
            if outputs:
                yield point("\n".join(outputs))
            async for event in report(
                client, question + "\n" + "\n".join(queries), sources, bool(queries)
            ):
                yield event
            return
    raise ValueError("工具轮次已耗尽")
