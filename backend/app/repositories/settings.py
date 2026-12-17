from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import UserSettings


async def find_settings(session: AsyncSession, user_id: int):
    statement = select(
        UserSettings.notification_enabled, UserSettings.history_enabled
    ).where(UserSettings.user_id == user_id)
    return (await session.execute(statement)).one_or_none()


async def update_settings(
    session: AsyncSession, user_id: int, changes: dict[str, bool]
) -> None:
    await session.execute(
        update(UserSettings).where(UserSettings.user_id == user_id).values(**changes)
    )
