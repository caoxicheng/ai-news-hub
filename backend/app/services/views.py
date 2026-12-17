import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BusinessError, Error
from app.db.session import transaction
from app.repositories import history, news

logger = logging.getLogger(__name__)


async def record_view(session: AsyncSession, news_id: int, user_id: int | None) -> None:
    async with transaction(session):
        enabled = False
        if user_id is not None:
            setting = await history.lock_history_setting(session, user_id)
            if setting is None:
                logger.warning("用户设置缺失，跳过个人浏览记录 user_id=%s", user_id)
            enabled = setting == 1

        if not await news.increment_views(session, news_id):
            raise BusinessError(Error.NEWS_NOT_FOUND)
        if user_id is not None and enabled:
            await history.upsert_view(session, user_id, news_id)
