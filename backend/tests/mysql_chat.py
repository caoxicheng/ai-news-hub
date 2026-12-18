"""本机集成验收。以外层事务回滚隔离测试账号和消息，跳过登录与限流。"""

import asyncio
import json
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai import memory
from app.core.config import Settings
from app.db.session import build_engine, get_session
from app.dependencies.auth import AuthenticatedUser, get_current_user
from app.main import create_app
from app.models import User

PATH = "/api/v1/users/me/chats"


async def main():
    cfg = Settings()
    assert (cfg.mysql_host, cfg.mysql_port, cfg.mysql_database) == (
        "127.0.0.1",
        3307,
        "ai_news_hub",
    )
    assert cfg.strata_key and cfg.strata_url == "http://127.0.0.1:18500/v1"
    app = create_app(cfg)
    engine = build_engine(cfg)
    try:
        async with engine.connect() as conn:
            outer = await conn.begin()
            try:
                async with AsyncSession(
                    conn,
                    join_transaction_mode="create_savepoint",
                    expire_on_commit=False,
                ) as db:
                    user = User(
                        username=uuid4().hex, password_hash="!", nickname="验收"
                    )
                    db.add(user)
                    await db.commit()
                    uid = user.id
                    app.dependency_overrides[get_session] = lambda: db
                    app.dependency_overrides[get_current_user] = lambda: (
                        AuthenticatedUser(uid, 1)
                    )
                    async with (
                        app.router.lifespan_context(app),
                        httpx.AsyncClient(
                            transport=httpx.ASGITransport(app=app),
                            base_url="http://test",
                        ) as c,
                    ):
                        with patch("app.api.chats.check_limit", new=AsyncMock()):
                            body = {}
                            for i, q in enumerate(
                                (
                                    "哪篇旧手机观察候鸟的报道提到了144条建议？",
                                    "他们第二阶段还会做什么？",
                                ),
                                1,
                            ):
                                r = await c.post(
                                    PATH + "/stream", json=dict(body, question=q)
                                )
                                assert r.status_code == 200
                                events = [
                                    json.loads(line[6:])
                                    for line in r.text.splitlines()
                                    if line
                                ]
                                print([e["type"] for e in events])
                                assert events[-1]["type"] == "done"
                                assert any(
                                    e["type"] == "point"
                                    and e["data"]["source"]
                                    and e["data"]["source"]["id"] == "10023"
                                    for e in events
                                )
                                cid = events[-1]["data"]["id"]
                                body = {"chat_id": cid, "turns": i}
                            assert (
                                await c.post(
                                    PATH + "/stream",
                                    json={"chat_id": cid, "question": "旧版本"},
                                )
                            ).status_code == 409
                            url = PATH + "/" + cid
                            assert len((await c.get(url)).json()["data"]["items"]) == 2
                            uid += 1
                            assert (await c.get(url)).status_code == 404
                            await c.delete(url)
                            uid -= 1
                            assert len((await c.get(PATH)).json()["data"]) == 1
                            await c.delete(url)
                            assert (await c.get(url)).status_code == 404

                            async def ask(question, **kwargs):
                                r = await c.post(
                                    PATH + "/stream",
                                    json={"question": question, **kwargs},
                                )
                                assert r.status_code == 200
                                events = [
                                    json.loads(line[6:])
                                    for line in r.text.splitlines()
                                    if line
                                ]
                                assert events[-1]["type"] == "done"
                                return "\n".join(
                                    e["data"]["text"]
                                    for e in events
                                    if e["type"] == "point"
                                ), events[-1]["data"]

                            body = {}
                            for q in ["你好", "我可以叫你小A吗", "你叫什么"]:
                                answer, info = await ask(q, **body)
                                body = {"chat_id": info["id"], "turns": info["turns"]}
                                print(q, answer[:100])
                            assert "小A" in answer
                            assert (await memory.read(db, uid))[
                                "assistant_name"
                            ] == "小A"
                            answer, _ = await ask("你好，你叫什么？")
                            assert "小A" in answer
                            await ask("我可以称呼你为小金吗？")
                            answer, _ = await ask("我之前叫你什么")
                            assert "小金" in answer
                            await ask("记住你叫小蓝")
                            await ask("记住叫我小林")
                            assert await memory.read(db, uid) == {
                                "assistant_name": "小蓝",
                                "user_name": "小林",
                            }
                            assert not await memory.read(db, uid + 1)
                            answer, _ = await ask("你叫什么？怎么称呼我？")
                            print("新会话", answer[:100])
                            assert "小蓝" in answer and "小林" in answer
                            await ask("忘记称呼")
                            assert not any((await memory.read(db, uid)).values())
                            assert outer.is_active
            finally:
                await outer.rollback()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
