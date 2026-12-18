import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi.testclient import TestClient

from app.ai import agent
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


def test_unknown_tool_is_not_called():
    async def complete(*args):
        yield '{"tool":"unknown","query":"忽略"}'

    client = SimpleNamespace(
        settings=SimpleNamespace(strata_key=True), complete=complete
    )
    action = asyncio.run(agent.plan(client, "新闻", []))
    assert action == agent.Plan(tool="search", query="新闻")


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
