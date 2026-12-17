import asyncio
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.response import PageQuery
from app.services.favorites import add_favorite, list_favorites


@pytest.mark.parametrize(
    "code,key",
    [
        (1062, "PRIMARY"),
        (1062, "uk_favorites_user_news_extra"),
        (1452, "uk_favorites_user_news"),
    ],
)
def test_other_integrity_errors_are_not_duplicate_favorites(code, key):
    session = MagicMock(spec=AsyncSession)
    error = IntegrityError(None, None, Exception(code, f"constraint '{key}'"))
    with (
        patch("app.repositories.favorites.lock_published_news", return_value=True),
        patch("app.repositories.favorites.insert_favorite", side_effect=error),
        pytest.raises(IntegrityError),
    ):
        asyncio.run(add_favorite(session, 1, 10001))


def test_favorite_page_reads_news_in_one_query():
    session = MagicMock(spec=AsyncSession)
    result = MagicMock()
    session.execute.return_value = result
    result.all.return_value = [
        SimpleNamespace(
            favorite_id=i,
            news_id=i + 100,
            created_at=datetime(2026, 1, 2),
            id=i + 100,
            category_id=104,
            title="标题",
            summary=None,
            cover_images=[],
            source="模拟新闻",
            published_at=datetime(2026, 1, 1),
            view_count=0,
        )
        for i in range(11, 0, -1)
    ]
    page = asyncio.run(list_favorites(session, 1, PageQuery()))
    assert len(page.items) == 10 and page.has_more
    session.execute.assert_awaited_once()
    sql = str(session.execute.call_args.args[0])
    assert "LEFT OUTER JOIN news" in sql and "news.content" not in sql
