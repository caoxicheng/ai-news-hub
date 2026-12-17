from datetime import UTC
from typing import Literal

from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BusinessError, Error
from app.db.session import DatabaseUnavailable, transaction
from app.repositories import notifications
from app.schemas.notifications import (
    NotificationDetail,
    NotificationListItem,
    ReadAllResult,
    ReadState,
    UnreadCount,
)
from app.schemas.response import Page, PageQuery
from app.services.cursors import UTC_SECONDS, Cursor


class NotificationCursor(Cursor):
    scope: Literal["notifications"]
    user_id: int
    created_at: str


def fields(row) -> dict:
    return {
        "id": str(row.id),
        "type": row.type,
        "title": row.title,
        "is_read": row.read_at is not None,
        "read_at": row.read_at.replace(tzinfo=UTC) if row.read_at else None,
        "created_at": row.created_at.replace(tzinfo=UTC),
    }


async def list_notifications(
    session: AsyncSession, user_id: int, query: PageQuery
) -> Page[NotificationListItem]:
    position = None
    if query.cursor is not None:
        cursor = NotificationCursor.decode(query.cursor)
        if cursor.user_id != user_id:
            raise BusinessError(Error.INVALID_CURSOR)
        position = cursor.position(cursor.created_at)
    try:
        rows = await notifications.list_notifications(
            session, user_id, query.page_size, position
        )
    except (OperationalError, PoolTimeout, OSError) as exc:
        raise DatabaseUnavailable from exc

    items = [
        NotificationListItem(**fields(row), preview=row.preview)
        for row in rows[: query.page_size]
    ]
    has_more = len(rows) > query.page_size
    next_cursor = None
    if has_more:
        last = items[-1]
        next_cursor = NotificationCursor(
            scope="notifications",
            user_id=user_id,
            id=int(last.id),
            created_at=last.created_at.strftime(UTC_SECONDS),
        ).encode()
    return Page[NotificationListItem](
        items=items,
        page_size=query.page_size,
        has_more=has_more,
        next_cursor=next_cursor,
    )


async def get_notification(
    session: AsyncSession, user_id: int, notification_id: int
) -> NotificationDetail:
    try:
        row = await notifications.get_notification(session, user_id, notification_id)
    except (OperationalError, PoolTimeout, OSError) as exc:
        raise DatabaseUnavailable from exc
    if row is None:
        raise BusinessError(Error.NOTIFICATION_NOT_FOUND)
    return NotificationDetail(**fields(row), content=row.content)


async def unread_count(session: AsyncSession, user_id: int) -> UnreadCount:
    try:
        count = await notifications.unread_count(session, user_id)
    except (OperationalError, PoolTimeout, OSError) as exc:
        raise DatabaseUnavailable from exc
    return UnreadCount(count=count)


async def mark_read(
    session: AsyncSession, user_id: int, notification_id: int
) -> ReadState:
    async with transaction(session):
        timestamp = await notifications.mark_read(session, user_id, notification_id)
        if timestamp is None:
            raise BusinessError(Error.NOTIFICATION_NOT_FOUND)
        return ReadState(id=str(notification_id), read_at=timestamp.replace(tzinfo=UTC))


async def mark_all_read(session: AsyncSession, user_id: int) -> ReadAllResult:
    async with transaction(session):
        count = await notifications.mark_all_read(session, user_id)
        return ReadAllResult(updated_count=count)


async def delete_notification(
    session: AsyncSession, user_id: int, notification_id: int
) -> None:
    async with transaction(session):
        await notifications.delete_notification(session, user_id, notification_id)
