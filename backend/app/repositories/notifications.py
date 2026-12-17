from datetime import datetime

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Notification

FIELDS = (
    Notification.id,
    Notification.type,
    Notification.title,
    Notification.read_at,
    Notification.created_at,
)


def owned(user_id: int, notification_id: int):
    return and_(Notification.user_id == user_id, Notification.id == notification_id)


def unread(user_id: int):
    return and_(Notification.user_id == user_id, Notification.read_at.is_(None))


async def list_notifications(
    session: AsyncSession,
    user_id: int,
    page_size: int,
    position: tuple[datetime, int] | None,
):
    statement = select(
        *FIELDS, func.left(Notification.content, 80).label("preview")
    ).where(Notification.user_id == user_id)
    created = Notification.created_at
    if position is not None:
        timestamp, last_id = position
        statement = statement.where(
            or_(
                created < timestamp,
                and_(created == timestamp, Notification.id < last_id),
            )
        )
    statement = statement.order_by(created.desc(), Notification.id.desc()).limit(
        page_size + 1
    )
    return (await session.execute(statement)).all()


async def get_notification(session: AsyncSession, user_id: int, notification_id: int):
    statement = select(*FIELDS, Notification.content).where(
        owned(user_id, notification_id)
    )
    return (await session.execute(statement)).one_or_none()


async def unread_count(session: AsyncSession, user_id: int) -> int:
    statement = select(func.count()).select_from(Notification).where(unread(user_id))
    return (await session.execute(statement)).scalar_one()


async def mark_read(
    session: AsyncSession, user_id: int, notification_id: int
) -> datetime | None:
    # 仅首次阅读写入时间。重复请求也读取数据库中保留的首次时间。
    await session.execute(
        update(Notification)
        .where(unread(user_id), Notification.id == notification_id)
        .values(read_at=func.utc_timestamp())
    )
    return await session.scalar(
        select(Notification.read_at)
        .where(owned(user_id, notification_id))
        .with_for_update()
    )


async def mark_all_read(session: AsyncSession, user_id: int) -> int:
    result = await session.execute(
        update(Notification).where(unread(user_id)).values(read_at=func.utc_timestamp())
    )
    return result.rowcount


async def delete_notification(
    session: AsyncSession, user_id: int, notification_id: int
) -> None:
    await session.execute(delete(Notification).where(owned(user_id, notification_id)))
