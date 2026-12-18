"""第十二课：在本地 Qdrant 建立新闻索引，命中后回 MySQL 校验可见性。"""

import argparse
import asyncio
import sys
from itertools import batched

import httpx
from sqlalchemy.exc import SQLAlchemyError

from app.ai.index import BATCH_SIZE, PATH, VECTOR, document, metadata
from app.db.session import DatabaseUnavailable
from app.models import News
from app.repositories.news import public_news
from scripts.embed_news import ollama_batch
from scripts.tool_news import fetch_rows

URL = "http://127.0.0.1:6333"


def articles(ids=None):
    statement = public_news().with_only_columns(
        News.id, News.category_id, News.title, News.content
    )
    if ids is not None:
        statement = statement.where(News.id.in_(ids))
    return asyncio.run(fetch_rows(statement.order_by(News.id)))


def result(response: httpx.Response):
    response.raise_for_status()
    body = response.json()
    if body.get("status") != "ok":
        raise ValueError("Qdrant 未确认操作成功")
    return body["result"]


def collection(client: httpx.Client, *, create: bool = False):
    response = client.get(PATH)
    if response.status_code == 404:
        if not create:
            raise ValueError("尚未建立新闻集合，请先运行 index --apply")
        result(client.put(PATH, json={"vectors": VECTOR}))
        response = client.get(PATH)
    info = result(response)
    config = info["config"]["params"]["vectors"]
    if any(config.get(k) != v for k, v in VECTOR.items()):
        raise ValueError("集合维度或距离度量不匹配，已停止，不覆盖原集合")
    return info


def index(client: httpx.Client, rows: list[dict]) -> int:
    if not rows:
        return 0
    collection(client, create=True)
    written = 0
    for batch in batched(rows, BATCH_SIZE):
        existing = result(
            client.post(
                PATH + "/points",
                json={
                    "ids": [r["id"] for r in batch],
                    "with_payload": True,
                    "with_vector": False,
                },
            )
        )
        known = {p["id"]: p["payload"] for p in existing}
        changed = [r for r in batch if known.get(r["id"]) != metadata(r)]
        if not changed:
            continue
        vectors = ollama_batch(
            [document(r) for r in changed], first_is_query=False
        ).vectors
        points = [
            {"id": row["id"], "vector": v, "payload": metadata(row)}
            for row, v in zip(changed, vectors, strict=True)
        ]
        outcome = result(
            client.put(PATH + "/points?wait=true", json={"points": points})
        )
        if outcome["status"] != "completed":
            raise ValueError("本批写入未完成，请重跑索引命令核对")
        written += len(points)
        print(f"已写入 {written} 篇", file=sys.stderr)
    return written


def retrieve_articles(
    client: httpx.Client, question: str, top: int, category: int | None = None
):
    collection(client)
    vector = ollama_batch([question]).vectors[0]
    body = {"query": vector, "limit": max(top, 20), "offset": 0, "with_payload": True}
    if category is not None:
        body["filter"] = {
            "must": [{"key": "category_id", "match": {"value": category}}]
        }
    hits = []
    while True:
        points = result(client.post(PATH + "/points/query", json=body))["points"]
        if not points:
            return hits
        # SQL 返回顺序与相似度无关。按原召回顺序组装，过滤已下架、禁用和已改稿记录。
        visible = {r["id"]: r for r in articles([p["id"] for p in points])}
        for point in points:
            row = visible.get(point["id"])
            if row and metadata(row) == point["payload"]:
                hits.append((point["score"], row))
                if len(hits) == top:
                    return hits
        if len(points) < body["limit"]:
            return hits
        body["offset"] += len(points)


def search(client: httpx.Client, question: str, top: int, category: int | None = None):
    return [
        (score, row["id"], row["title"])
        for score, row in retrieve_articles(client, question, top, category)
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("index", help="默认仅预览本地可见新闻")
    build.add_argument(
        "--apply", action="store_true", help="创建缺失集合并更新有变化的新闻向量"
    )
    commands.add_parser("status", help="核对集合配置与实际点数")
    query = commands.add_parser("search", help="语义检索公开新闻")
    query.add_argument("question")
    query.add_argument("--top", type=int, default=5)
    query.add_argument("--category", type=int, help="按频道 ID 过滤，例如科技为 101")
    args = parser.parse_args()
    try:
        with httpx.Client(base_url=URL, trust_env=False, timeout=30) as client:
            if args.command == "index":
                rows = articles()
                print(f"本地公开新闻 {len(rows)} 篇")
                if args.apply:
                    written = index(client, rows)
                    print(f"写入 {written} 篇，跳过 {len(rows) - written} 篇")
                else:
                    print("仅预览，未调用 Ollama 或写入 Qdrant")
            elif args.command == "status":
                info = collection(client)
                count = result(
                    client.post(PATH + "/points/count", json={"exact": True})
                )["count"]
                print(PATH, info["status"], VECTOR, f"{count} 个向量点")
            else:
                if (
                    not args.question.strip()
                    or not 1 <= args.top <= 20
                    or (args.category is not None and args.category <= 0)
                ):
                    parser.error("问题不能为空，top 为 1 至 20，频道 ID 必须为正数")
                hits = search(client, args.question.strip(), args.top, args.category)
                if not hits:
                    print("当前索引中没有符合条件的可见新闻")
                for score, news_id, title in hits:
                    print(f"{score:.4f}  {news_id}  {title}")
    except httpx.HTTPError as exc:
        sys.exit(f"本机 Qdrant 请求失败（{type(exc).__name__}），请检查服务和集合")
    except (SQLAlchemyError, DatabaseUnavailable):
        sys.exit("无法读取本地 MySQL，请检查开发库配置")
    except ValueError as exc:
        sys.exit(str(exc))


if __name__ == "__main__":
    main()
