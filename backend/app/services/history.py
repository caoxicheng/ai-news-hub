from datetime import UTC
from typing import Literal

from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BusinessError, Error
from app.db.session import DatabaseUnavailable, transaction
from app.repositories import history
from app.schemas.history import BrowsingHistoryItem
from app.schemas.response import Page, PageQuery
from app.services.cursors import UTC_MICROSECONDS, Cursor
from app.services.news import to_item


class HistoryCursor(Cursor):
    scope: Literal["history"]
    user_id: int
    last_viewed_at: str


async def list_history(
    session: AsyncSession, user_id: int, query: PageQuery
) -> Page[BrowsingHistoryItem]:
    position = None
    if query.cursor is not None:
        cursor = HistoryCursor.decode(query.cursor)
        if cursor.user_id != user_id:
            raise BusinessError(Error.INVALID_CURSOR)
        position = cursor.position(cursor.last_viewed_at, UTC_MICROSECONDS)

    try:
        rows = await history.list_history(session, user_id, query.page_size, position)
    except (OperationalError, PoolTimeout, OSError) as exc:
        raise DatabaseUnavailable from exc

    items = [
        BrowsingHistoryItem(
            id=str(row.history_id),
            news_id=str(row.news_id),
            view_count=row.personal_views,
            first_viewed_at=row.created_at.replace(tzinfo=UTC),
            last_viewed_at=row.last_viewed_at.replace(tzinfo=UTC),
            is_available=row.id is not None,
            news=to_item(row) if row.id is not None else None,
        )
        for row in rows[: query.page_size]
    ]
    has_more = len(rows) > query.page_size
    next_cursor = None
    if has_more:
        last = items[-1]
        next_cursor = HistoryCursor(
            scope="history",
            user_id=user_id,
            id=int(last.id),
            last_viewed_at=last.last_viewed_at.strftime(UTC_MICROSECONDS),
        ).encode()
    return Page[BrowsingHistoryItem](
        items=items,
        page_size=query.page_size,
        has_more=has_more,
        next_cursor=next_cursor,
    )


async def remove_history_item(
    session: AsyncSession, user_id: int, news_id: int
) -> None:
    async with transaction(session):
        await history.delete_history_item(session, user_id, news_id)


async def clear_history(session: AsyncSession, user_id: int) -> None:
    async with transaction(session):
        await history.clear_history(session, user_id)
