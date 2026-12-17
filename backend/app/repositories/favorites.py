from datetime import datetime

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Favorite, News
from app.repositories.news import NEWS_LIST_COLUMNS


async def count_favorites(session: AsyncSession, user_id: int) -> int:
    # 下架新闻仍计入收藏数，只统计当前用户的收藏关系。
    statement = (
        select(func.count()).select_from(Favorite).where(Favorite.user_id == user_id)
    )
    return (await session.execute(statement)).scalar_one()


async def list_favorites(
    session: AsyncSession,
    user_id: int,
    page_size: int,
    position: tuple[datetime, int] | None,
):
    # 发布条件放在 ON 中，保留下架新闻的收藏记录。
    statement = (
        select(
            Favorite.id.label("favorite_id"),
            Favorite.news_id,
            Favorite.created_at,
            *NEWS_LIST_COLUMNS,
        )
        .select_from(Favorite)
        .outerjoin(News, and_(News.id == Favorite.news_id, News.status == 1))
        .where(Favorite.user_id == user_id)
    )
    if position is not None:
        timestamp, favorite_id = position
        statement = statement.where(
            or_(
                Favorite.created_at < timestamp,
                and_(Favorite.created_at == timestamp, Favorite.id < favorite_id),
            )
        )
    statement = statement.order_by(
        Favorite.created_at.desc(), Favorite.id.desc()
    ).limit(page_size + 1)
    return (await session.execute(statement)).all()


async def lock_published_news(session: AsyncSession, news_id: int) -> bool:
    # 共享锁允许并发收藏，阻止新闻在本次提交前被下架。
    statement = (
        select(News.id)
        .where(News.id == news_id, News.status == 1)
        .with_for_update(read=True)
    )
    return await session.scalar(statement) is not None


async def insert_favorite(
    session: AsyncSession, user_id: int, news_id: int
) -> datetime:
    favorite = Favorite(user_id=user_id, news_id=news_id)
    session.add(favorite)
    await session.flush()
    await session.refresh(favorite, attribute_names=["created_at"])
    return favorite.created_at


async def favorited_at(
    session: AsyncSession, user_id: int, news_id: int
) -> datetime | None:
    statement = select(Favorite.created_at).where(
        Favorite.user_id == user_id, Favorite.news_id == news_id
    )
    return await session.scalar(statement)


async def delete_favorite(session: AsyncSession, user_id: int, news_id: int) -> None:
    # 只操作当前账号的收藏关系，新闻下架后仍允许移除。
    statement = delete(Favorite).where(
        Favorite.user_id == user_id, Favorite.news_id == news_id
    )
    await session.execute(statement)
