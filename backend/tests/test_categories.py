from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.redis import get_redis
from app.db.session import get_optional_session
from app.main import create_app

PATH = "/api/v1/categories"
ITEMS = [{"id": 101, "name": "科技"}]


@pytest.fixture
def catalog():
    app = create_app(Settings(_env_file=None, mysql_password=None))
    db = MagicMock(spec=AsyncSession)
    db.execute.return_value = MagicMock()
    db.execute.return_value.all.return_value = [SimpleNamespace(**ITEMS[0])]
    redis = AsyncMock()
    redis.get.return_value = None
    app.dependency_overrides[get_redis] = lambda: redis
    app.dependency_overrides[get_optional_session] = lambda: db
    with TestClient(app) as client:
        yield client, db, redis


def test_guest_then_cache_hit(catalog):
    client, db, redis = catalog
    first = client.get(PATH)
    assert first.status_code == 200 and first.json()["data"] == ITEMS
    redis.get.assert_awaited_once_with("news:categories")
    redis.set.assert_awaited_once_with(
        "news:categories", '[{"id":101,"name":"科技"}]'.encode(), ex=86400
    )
    redis.get.return_value = redis.set.await_args.args[1].decode()
    assert client.get(PATH).json() == first.json()
    db.execute.assert_awaited_once()
    redis.set.assert_awaited_once()


def test_empty_list_is_cached(catalog):
    client, db, redis = catalog
    db.execute.return_value.all.return_value = []
    assert client.get(PATH).json()["data"] == []
    redis.get.return_value = "[]"
    assert client.get(PATH).json()["data"] == []
    db.execute.assert_awaited_once()
    redis.set.assert_awaited_once_with("news:categories", b"[]", ex=86400)


@pytest.mark.parametrize(
    "broken",
    [
        "bad json",
        "null",
        '[{"id":"101","name":"科技"}]',
        '[{"id":101,"name":"科技","status":0}]',
    ],
)
def test_repair_invalid_cache(catalog, broken):
    client, _, redis = catalog
    redis.get.return_value = broken
    assert client.get(PATH).json()["data"] == ITEMS
    redis.set.assert_awaited_once()


@pytest.mark.parametrize("operation", ["get", "set"])
def test_redis_outage(catalog, operation):
    client, db, redis = catalog
    getattr(redis, operation).side_effect = ConnectionError("private")
    result = client.get(PATH)
    assert result.status_code == 200 and result.json()["data"] == ITEMS
    db.execute.assert_awaited_once()
    if operation == "get":
        redis.set.assert_not_awaited()


def test_database_unavailable(catalog):
    client, db, redis = catalog
    db.execute.side_effect = OSError("private")
    result = client.get(PATH)
    assert result.status_code == 503 and result.json()["code"] == 50001
    assert "private" not in result.text
    redis.set.assert_not_awaited()
