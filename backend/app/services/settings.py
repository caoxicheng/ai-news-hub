import logging

from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BusinessError, Error
from app.db.session import DatabaseUnavailable, transaction
from app.repositories import settings
from app.schemas.settings import SettingsResponse, SettingsUpdate

logger = logging.getLogger(__name__)


async def get_settings(session: AsyncSession, user_id: int) -> SettingsResponse:
    try:
        row = await settings.find_settings(session, user_id)
    except (OperationalError, PoolTimeout, OSError) as exc:
        raise DatabaseUnavailable from exc
    if row is None:
        logger.error("用户设置记录缺失 user_id=%s", user_id)
        raise BusinessError(Error.INTERNAL)
    return SettingsResponse(
        notification_enabled=bool(row.notification_enabled),
        history_enabled=bool(row.history_enabled),
    )


async def update_settings(
    session: AsyncSession, user_id: int, body: SettingsUpdate
) -> SettingsResponse:
    # 仅更新显式提交的列，避免覆盖其他设备刚修改的开关。
    changes = body.model_dump(exclude_unset=True)
    async with transaction(session):
        await settings.update_settings(session, user_id, changes)
        return await get_settings(session, user_id)
