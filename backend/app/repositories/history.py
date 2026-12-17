from sqlalchemy import func, select
from sqlalchemy.dialects.mysql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BrowsingHistory, UserSettings


async def lock_history_setting(session: AsyncSession, user_id: int) -> int | None:
    # 锁持有至事务结束，避免用户关闭记录后仍按旧设置写入。
    return await session.scalar(
        select(UserSettings.history_enabled)
        .where(UserSettings.user_id == user_id)
        .with_for_update(read=True)
    )


async def upsert_view(session: AsyncSession, user_id: int, news_id: int) -> None:
    # 首次浏览由数据库填充时间和次数；重复浏览保留 created_at。
    statement = insert(BrowsingHistory).values(user_id=user_id, news_id=news_id)
    await session.execute(
        statement.on_duplicate_key_update(
            view_count=BrowsingHistory.view_count + 1,
            last_viewed_at=func.greatest(
                BrowsingHistory.last_viewed_at, func.utc_timestamp(6)
            ),
        )
    )
