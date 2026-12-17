import asyncio
import base64
import json
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.redis import get_redis
from app.db.session import get_session
from app.main import create_app
from app.repositories.news import list_statement
from app.schemas.news import NewsListItem, NewsQuery
from app.services.news import make_page
from app.services.news_cursor import decode_cursor
from app.services.views import record_view

PATH = "/api/v1/news"


@pytest.fixture
def client():
    app = create_app(Settings(_env_file=None))
    app.dependency_overrides[get_session] = lambda: MagicMock(spec=AsyncSession)
    app.dependency_overrides[get_redis] = lambda: AsyncMock()
    with TestClient(app) as guest:
        yield guest


@pytest.mark.parametrize(
    "params",
    [
        {"page_size": 0},
        {"page_size": 51},
        {"category_id": 0},
        {"category_id": -1},
        {"keyword": " "},
        {"keyword": "词" * 51},
    ],
)
def test_query_validation(client, params):
    response = client.get(PATH, params=params)
    assert response.status_code == 422 and response.json()["code"] == 40001


@pytest.mark.parametrize("cursor", ["", "A", "!!!", "a" * 1025, "e30", "W10"])
def test_bad_cursor(client, cursor):
    response = client.get(PATH, params={"cursor": cursor})
    assert response.status_code == 400 and response.json()["code"] == 40005


@pytest.mark.parametrize(
    "change",
    [
        {"scope": "history"},
        {"id": True},
        {"id": -1},
        {"id": "2"},
        {"category_id": 2},
        {"keyword": "别的"},
        {"published_at": "2026-02-31T00:00:00Z"},
    ],
)
def test_cursor_scope_and_types(client, change):
    raw = {
        "scope": "news",
        "id": 3,
        "keyword": None,
        "category_id": None,
        "published_at": "2026-12-15T00:00:00Z",
    } | change
    token = base64.urlsafe_b64encode(json.dumps(raw).encode()).decode().rstrip("=")
    assert client.get(PATH, params={"cursor": token}).json()["code"] == 40005


def test_page_boundary():
    rows = [
        NewsListItem(
            id=str(i),
            category_id=101,
            title="测试",
            summary=None,
            source="测试",
            cover_images=[],
            published_at=datetime(2026, 12, 15, tzinfo=UTC),
            view_count=0,
        )
        for i in (3, 2, 1)
    ]
    query = NewsQuery(page_size=2, keyword="  测试  ")
    page = make_page(query, rows)
    assert page.items == rows[:2] and page.has_more
    assert decode_cursor(NewsQuery(cursor=page.next_cursor, keyword="测试")) == (
        datetime(2026, 12, 15),
        2,
    )
    last = make_page(query, rows[:2])
    assert not last.has_more and last.next_cursor is None
    assert "news.content" not in str(list_statement(query, None))


def test_empty_hot_news(client):
    db = MagicMock(spec=AsyncSession)
    db.execute.return_value = MagicMock()
    db.execute.return_value.all.return_value = []
    redis = AsyncMock()
    redis.get.return_value = None
    client.app.dependency_overrides[get_session] = lambda: db
    client.app.dependency_overrides[get_redis] = lambda: redis
    assert client.get(PATH + "/hot").json()["data"] == []
    redis.set.assert_awaited_once_with("news:hot", b"[]", ex=300)
    redis.get.return_value = "[]"
    assert client.get(PATH + "/hot").json()["data"] == []
    db.execute.assert_awaited_once()


@pytest.mark.parametrize("invalid", ["0", "-1", "abc", str(2**64)])
@pytest.mark.parametrize("suffix", ["", "/related"])
def test_bad_detail_id(client, invalid, suffix):
    response = client.get(f"{PATH}/{invalid}{suffix}")
    assert response.status_code == 422 and response.json()["code"] == 40001


def test_detail_invalid_token_is_not_guest(client):
    response = client.get(PATH + "/10001", headers={"Authorization": "Basic invalid"})
    assert response.status_code == 401 and response.json()["code"] == 10004


def test_view_rejects_invalid_credentials(client):
    result = client.post(
        PATH + "/10001/views", headers={"Authorization": "Basic invalid"}
    )
    assert result.status_code == 401 and result.json()["code"] == 10004


def test_view_missing_settings(caplog):
    session = MagicMock(spec=AsyncSession)
    with (
        patch("app.repositories.history.lock_history_setting", return_value=None),
        patch("app.repositories.news.increment_views", return_value=True) as increment,
        patch("app.repositories.history.upsert_view") as upsert,
    ):
        asyncio.run(record_view(session, 10001, 42))
    increment.assert_awaited_once_with(session, 10001)
    upsert.assert_not_awaited()
    assert "用户设置缺失" in caplog.text
