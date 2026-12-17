from datetime import datetime

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Category, News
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


async def list_news(
    session: AsyncSession, query: NewsQuery, position: tuple[datetime, int] | None
):
    return (await session.execute(list_statement(query, position))).all()


async def visible_positions(session: AsyncSession, query: NewsQuery):
    # 命中缓存时只核对首屏顺序、分类和时间，避免读取摘要与封面。
    statement = list_statement(query, None).with_only_columns(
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
