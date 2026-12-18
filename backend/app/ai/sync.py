"""手动同步可见新闻。默认只读预览，不删除下架点。"""

import argparse
import asyncio

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.client import Clients
from app.ai.index import BATCH_SIZE, VECTOR, document, metadata
from app.core.config import Settings
from app.db.session import build_engine
from app.models import News
from app.repositories.news import public_news


async def sync(client, engine, apply):
    url = client.collection
    http = client.http
    info = await http.get(url)
    if info.status_code == 404 and apply:
        (await http.put(url, json={"vectors": VECTOR})).raise_for_status()
        info = await http.get(url)
    exists = info.status_code != 404
    if exists:
        config = info.raise_for_status().json()["result"]["config"]["params"]["vectors"]
        if any(config.get(k) != v for k, v in VECTOR.items()):
            raise ValueError("集合配置不匹配")
    elif apply:
        raise ValueError("集合创建失败")
    last = total = changed = 0
    while True:
        async with AsyncSession(engine) as session:
            result = await session.execute(
                public_news()
                .with_only_columns(News.id, News.category_id, News.title, News.content)
                .where(News.id > last)
                .order_by(News.id)
                .limit(BATCH_SIZE)
            )
            rows = result.mappings().all()
        if not rows:
            return total, changed
        total += len(rows)
        last = rows[-1]["id"]
        known = {}
        if exists:
            response = await http.post(
                url + "/points",
                json={
                    "ids": [r["id"] for r in rows],
                    "with_payload": True,
                    "with_vector": False,
                },
            )
            known = {
                p["id"]: p["payload"]
                for p in response.raise_for_status().json()["result"]
            }
        pending = [r for r in rows if known.get(r["id"]) != metadata(r)]
        changed += len(pending)
        if apply and pending:
            vectors = await client.embed([document(r) for r in pending])
            points = [
                {"id": r["id"], "vector": v, "payload": metadata(r)}
                for r, v in zip(pending, vectors, strict=True)
            ]
            response = await http.put(
                url + "/points?wait=true", json={"points": points}
            )
            if response.raise_for_status().json()["result"]["status"] != "completed":
                raise ValueError("写入未完成")


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    apply = parser.parse_args().apply
    settings = Settings()
    engine = build_engine(settings)
    try:
        async with httpx.AsyncClient(trust_env=False, timeout=60) as http:
            total, changed = await sync(Clients(settings, http), engine, apply)
            print("可见新闻", total, "已同步" if apply else "待同步", changed)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
