from datetime import datetime

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.dialects.mysql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BrowsingHistory, News, UserSettings
from app.repositories.news import NEWS_LIST_COLUMNS


async def list_history(
    session: AsyncSession,
    user_id: int,
    page_size: int,
    position: tuple[datetime, int] | None,
):
    # 历史开关只控制写入。已下架新闻也要保留个人浏览时间和次数。
    statement = (
        select(
            BrowsingHistory.id.label("history_id"),
            BrowsingHistory.news_id,
            BrowsingHistory.view_count.label("personal_views"),
            BrowsingHistory.created_at,
            BrowsingHistory.last_viewed_at,
            *NEWS_LIST_COLUMNS,
        )
        .select_from(BrowsingHistory)
        .outerjoin(News, and_(News.id == BrowsingHistory.news_id, News.status == 1))
        .where(BrowsingHistory.user_id == user_id)
    )
    viewed = BrowsingHistory.last_viewed_at
    if position is not None:
        timestamp, history_id = position
        statement = statement.where(
            or_(
                viewed < timestamp,
                and_(viewed == timestamp, BrowsingHistory.id < history_id),
            )
        )
    statement = statement.order_by(viewed.desc(), BrowsingHistory.id.desc()).limit(
        page_size + 1
    )
    return (await session.execute(statement)).all()


async def delete_history_item(
    session: AsyncSession, user_id: int, news_id: int
) -> None:
    statement = delete(BrowsingHistory).where(
        BrowsingHistory.user_id == user_id, BrowsingHistory.news_id == news_id
    )
    await session.execute(statement)


async def clear_history(session: AsyncSession, user_id: int) -> None:
    await session.execute(
        delete(BrowsingHistory).where(BrowsingHistory.user_id == user_id)
    )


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
