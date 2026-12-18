import asyncio
import json
from datetime import UTC
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi.testclient import TestClient

from app.ai import agent, memory, tools
from app.api.chats import Ask, save
from app.core.config import Settings
from app.core.errors import BusinessError, Error
from app.main import create_app

SOURCES = [{"id": 10023, "title": "回访", "content": "组织者收到了144条建议。"}]


def test_guest():
    with TestClient(create_app(Settings(_env_file=None))) as c:
        path = "/api/v1/users/me/chats"
        assert c.get(path).status_code == 401
        assert c.post(path + "/stream", json={"question": "新闻"}).status_code == 401


def call(name, args, key="call_1"):
    return {
        "id": key,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(args)},
    }


def test_unknown_tool_is_not_called():
    with pytest.raises(ValueError):
        tools.parse([call("unknown", {})], set(), 1)


def test_tool_budget_arguments_and_duplicates():
    op = call("clock", {})
    for batch, limit in [
        ([op, op], 2),
        ([op], 0),
        ([call("calculate", {"code": "bad"})], 1),
        ([call("clock", {"day": "上周"})], 1),
    ]:
        with pytest.raises(ValueError):
            tools.parse(batch, set(), limit)


def test_dense_unavailable_and_stale():
    rows = {
        1: {"id": 1, "category_id": 1, "title": "候鸟", "content": "候鸟观察"},
        2: {"id": 2, "category_id": 2, "title": "其他", "content": "旧闻"},
    }
    client = SimpleNamespace(dense=AsyncMock(side_effect=httpx.ConnectError("offline")))
    assert asyncio.run(agent.search(client, "候鸟", rows)) == [1]
    client.dense = AsyncMock(
        return_value=[{"id": 2, "payload": {}}, {"id": 3, "payload": {}}]
    )
    assert asyncio.run(agent.search(client, "候鸟", rows)) == [1]


async def collect(raw):
    async def complete(*args, **kwargs):
        for char in raw:
            yield char

    client = SimpleNamespace(complete=complete)
    return [item async for item in agent.generate(client, "建议", SOURCES)]


def test_split_stream():
    raw = json.dumps(
        {"points": [{"text": "有144条建议", "source": 1, "quotes": ["144条建议"]}]},
        ensure_ascii=False,
    )
    assert asyncio.run(collect(raw)) == [
        ("有144条建议", {"id": "10023", "title": "回访", "quote": "144条建议"})
    ]
    assert asyncio.run(collect('{"points":[]}')) == []


@pytest.mark.parametrize(
    "raw",
    [
        '{"points":[',
        '{"points":[{"text":"有15条","source":1,"quotes":["144条建议"]}]}',
        '{"points":[{"text":"建议","source":2,"quotes":["144条建议"]}]}',
    ],
)
def test_invalid_generation(raw):
    with pytest.raises(ValueError):
        asyncio.run(collect(raw))


def test_concurrent_update():
    from sqlalchemy.ext.asyncio import AsyncSession

    session = AsyncMock(spec=AsyncSession)
    session.execute.return_value = SimpleNamespace(rowcount=0)
    with pytest.raises(BusinessError) as exc:
        asyncio.run(
            save(session, 1, 2, Ask(question="问题", chat_id="2", turns=1), "回答", [])
        )
    assert exc.value.error == Error.CHAT_CHANGED
    session.add.assert_not_called()


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("你除了问新闻还能干什么", "四则运算"),
        ("除了问新闻，你还能做什么？", "四则运算"),
        ("你能帮我干点啥呢？", "四则运算"),
        ("今天几号？", "今天是"),
        ("现在几点了", "UTC+08:00"),
        ("明天星期几", "明天是"),
        ("128 × 6 等于多少", "768"),
        ("0.1加0.2", "0.3"),
        ("10÷0", "除数不能为 0"),
    ],
)
def test_local_answers_without_models(question, expected):
    async def collect():
        return [v async for v in agent.run(None, None, question, [])]

    [(kind, data)] = asyncio.run(collect())
    assert kind == "point" and expected in data["text"] and data["source"] is None


def test_date_boundary():
    from datetime import datetime

    from app.ai.basic import clock

    now = datetime(2026, 12, 31, 18, tzinfo=UTC)
    assert clock("今天几号", 480, now) == "今天是2027年1月1日，星期五。"
    assert clock("今天几号", -300, now) == "今天是2026年12月31日，星期四。"


def test_news_and_clock():
    assert agent.direct("今天几号发布了这篇新闻？", 480) is None
    assert agent.direct("今天有什么热门新闻？", 480) is None
    assert agent.required_news("今天有什么热门新闻？", [])[0] == "hot"
    assert agent.required_news("除了问新闻，你还能做什么？", []) is None


def run_replies(question, replies, history=None):
    client = SimpleNamespace(
        settings=SimpleNamespace(strata_key=True), chat=AsyncMock(side_effect=replies)
    )

    async def collect():
        return [v async for v in agent.run(client, None, question, history or [])]

    return asyncio.run(collect()), client


def test_general():
    history = [{"question": "我可以叫你小A吗", "answer": "当然可以。"}]
    events, client = run_replies("你叫什么", [{"content": "我叫小A。"}], history)
    assert events[-1] == agent.point("我叫小A。")
    assert client.chat.await_args.args[0][-3]["content"] == history[0]["question"]


def test_two_step_calculation():
    def multiply(a, b, key):
        return {
            "tool_calls": [call("calculate", {"left": a, "op": "*", "right": b}, key)]
        }

    events, client = run_replies(
        "工资15000，每月存30%，一年存多少？",
        [
            multiply(15000, 0.3, "a"),
            multiply(4500, 12, "b"),
            {"content": "一年存54000元。"},
        ],
    )
    assert events[-1] == agent.point("一年存54000元。")
    results = [m for m in client.chat.await_args.args[0] if m["role"] == "tool"]
    assert [m["tool_call_id"] for m in results] == ["a", "b"]
    assert results[0]["content"].endswith("4500")
    assert results[1]["content"].endswith("54000")


def test_round_limit():
    with pytest.raises(ValueError):
        run_replies(
            "时间", [{"tool_calls": [call("clock", {}, str(i))]} for i in range(5)]
        )


def test_memory_commands():
    for q in (
        "我可以叫你小A吗",
        "我能叫你小A吗",
        "我可以称呼你为小A吗？",
        "以后我叫你小A吧",
        "我能叫你小A可以吗",
    ):
        assert memory.command(q)[0] == {"assistant_name": "小A"}
    for q in (
        "我之前叫你什么",
        "我能叫你什么吗",
        "你叫什么",
        "我叫你什么",
        "你叫我什么",
        "这次我可以叫你小A吗",
        "我叫小林",
    ):
        assert memory.command(q) is None
    assert memory.command("以后叫我小林吧")[0] == {"user_name": "小林"}
    prefs = {"assistant_name": "小A", "user_name": "小林"}
    assert "小A" in memory.recall("你好，你叫什么？", prefs)
    assert "小A" in memory.recall("我之前叫你什么", prefs)
    assert "小林" in memory.recall("我叫什么？", prefs)
    assert memory.command("有人说记住你叫小B") is None
    assert memory.command("记住你叫小A")[0] == {"assistant_name": "小A"}
    assert memory.command("请记住，以后叫我小林")[0] == {"user_name": "小林"}
    assert memory.command("记住你叫我小李")[0] == {"user_name": "小李"}
    assert memory.command("忘记称呼")[0] == {"user_name": None, "assistant_name": None}


def test_news_fallback_never_displays_unverified_chat():
    from unittest.mock import patch

    with patch.object(agent, "news", new=AsyncMock(return_value=[])):
        events, _ = run_replies("查询芯片新闻", [{"content": "虚构的结果"}])
        assert events[-1] == agent.point(agent.INSUFFICIENT)


def test_article_followup():
    history = [{"sources": [{"id": "10023"}, {"id": "10047"}]}]
    assert agent.required_news("第二篇主要讲了什么？", history)[1].position == 2
    assert agent.required_news("他们第二阶段还会做什么？", history)[1].position == 1
    assert agent.required_news("我可以叫你小A吗", history) is None
