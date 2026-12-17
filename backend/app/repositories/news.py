from datetime import datetime

from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Category, Favorite, News
from app.schemas.news import NewsQuery


async def category_enabled(session: AsyncSession, category_id: int) -> bool:
    return (
        await session.scalar(
            select(Category.id).where(
                Category.id == category_id, Category.is_enabled == 1
            )
        )
        is not None
    )


HOT_LIMIT = 20
RELATED_LIMIT = 5


def public_news():
    return (
        select(
            News.id,
            News.category_id,
            News.title,
            News.summary,
            News.cover_images,
            News.source,
            News.view_count,
            News.published_at,
        )
        .join(Category, News.category_id == Category.id)
        .where(Category.is_enabled == 1, News.status == 1)
    )


def list_statement(query: NewsQuery, position: tuple[datetime, int] | None):
    statement = public_news()
    if query.category_id is not None:
        statement = statement.where(News.category_id == query.category_id)
    if query.keyword is not None:
        statement = statement.where(News.title.contains(query.keyword, autoescape=True))
    if position is not None:
        time, news_id = position
        statement = statement.where(
            or_(
                News.published_at < time,
                and_(News.published_at == time, News.id < news_id),
            )
        )
    return statement.order_by(News.published_at.desc(), News.id.desc()).limit(
        query.page_size + 1
    )


async def list_news(session: AsyncSession, statement):
    return (await session.execute(statement)).all()


async def visible_positions(session: AsyncSession, statement):
    # 命中缓存时只核对列表顺序、分类和时间，避免读取摘要与封面。
    statement = statement.with_only_columns(
        News.id, News.category_id, News.published_at
    )
    return (await session.execute(statement)).all()


async def list_hot(session: AsyncSession):
    statement = (
        public_news().order_by(News.view_count.desc(), News.id.desc()).limit(HOT_LIMIT)
    )
    return (await session.execute(statement)).all()


async def visible_categories(session: AsyncSession, ids: list[int]) -> dict[int, int]:
    # 命中时只按主键核对候选项，不再对全部新闻按浏览量排序。
    statement = (
        public_news()
        .with_only_columns(News.id, News.category_id)
        .where(News.id.in_(ids))
    )
    return {row.id: row.category_id for row in await session.execute(statement)}


async def published_article(session: AsyncSession, news_id: int) -> News | None:
    # 禁用分类只影响分发，已发布原文仍可通过链接打开。
    statement = select(News).where(News.id == news_id, News.status == 1)
    return await session.scalar(statement)


async def published_view_count(session: AsyncSession, news_id: int) -> int | None:
    statement = select(News.view_count).where(News.id == news_id, News.status == 1)
    return await session.scalar(statement)


async def is_favorited(session: AsyncSession, user_id: int, news_id: int) -> bool:
    statement = select(Favorite.id).where(
        Favorite.user_id == user_id, Favorite.news_id == news_id
    )
    return await session.scalar(statement) is not None


async def related_source(session: AsyncSession, news_id: int):
    # 保留禁用分类的记录，区分“原文失效”和“停止推荐”。
    statement = (
        select(News.category_id, Category.is_enabled)
        .join(Category, News.category_id == Category.id)
        .where(News.id == news_id, News.status == 1)
    )
    return (await session.execute(statement)).one_or_none()


def related_statement(category_id: int, news_id: int):
    return (
        public_news()
        .where(News.category_id == category_id, News.id != news_id)
        .order_by(News.published_at.desc(), News.id.desc())
        .limit(RELATED_LIMIT)
    )


async def increment_views(session: AsyncSession, news_id: int) -> bool:
    # 与直接访问详情一致，已发布但分类禁用的原文仍可计数。
    result = await session.execute(
        update(News)
        .where(News.id == news_id, News.status == 1)
        .values(view_count=News.view_count + 1)
    )
    return result.rowcount == 1
