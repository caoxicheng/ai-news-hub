"""新闻游标只用于定位，分类和可见性由查询独立校验。"""

from datetime import UTC, datetime
from typing import Literal

from app.core.errors import BusinessError, Error
from app.schemas.news import NewsListItem, NewsQuery
from app.services.cursors import UTC_SECONDS, Cursor


class NewsCursor(Cursor):
    scope: Literal["news"]
    category_id: int | None
    keyword: str | None
    published_at: str


def encode_cursor(query: NewsQuery, last: NewsListItem) -> str:
    cursor = NewsCursor(
        scope="news",
        category_id=query.category_id,
        keyword=query.keyword,
        published_at=last.published_at.astimezone(UTC).strftime(UTC_SECONDS),
        id=int(last.id),
    )
    return cursor.encode()


def decode_cursor(query: NewsQuery) -> tuple[datetime, int] | None:
    if query.cursor is None:
        return None
    cursor = NewsCursor.decode(query.cursor)
    if cursor.category_id != query.category_id or cursor.keyword != query.keyword:
        raise BusinessError(Error.INVALID_CURSOR)
    return cursor.position(cursor.published_at)
