import logging
from datetime import UTC

from pydantic import TypeAdapter, ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BusinessError, Error
from app.db.session import transaction
from app.repositories import news
from app.schemas.news import NewsListItem, NewsQuery
from app.schemas.response import Page
from app.services.news_cursor import decode_cursor, encode_cursor

logger = logging.getLogger(__name__)
HOT_KEY = "news:hot"
LIST_TTL = 300
_items = TypeAdapter(list[NewsListItem])


def first_page_key(category_id: int | None) -> str:
    if category_id is None:
        return "news:list:recommended:first"
    return f"news:list:category:{category_id}:first"


def make_page(query: NewsQuery, rows: list[NewsListItem]) -> Page[NewsListItem]:
    items = rows[: query.page_size]
    has_more = len(rows) > query.page_size
    return Page[NewsListItem](
        items=items,
        page_size=query.page_size,
        has_more=has_more,
        next_cursor=encode_cursor(query, items[-1]) if has_more else None,
    )


def to_items(rows) -> list[NewsListItem]:
    return [
        NewsListItem(
            id=str(row.id),
            category_id=row.category_id,
            title=row.title,
            summary=row.summary,
            cover_images=row.cover_images,
            source=row.source,
            view_count=row.view_count,
            published_at=row.published_at.replace(tzinfo=UTC),
        )
        for row in rows
    ]


async def read_cache(redis: Redis, key: str) -> tuple[list[NewsListItem] | None, bool]:
    """返回列表及本次是否适合写回，读超时后避免再次等待 Redis。"""
    try:
        raw = await redis.get(key)
        if raw is not None:
            return _items.validate_json(raw), True
    except (ValidationError, UnicodeDecodeError):
        logger.warning("新闻缓存格式无效，重新查询 key=%s", key)
    except (RedisError, OSError):
        logger.warning("新闻缓存不可用，回源 MySQL key=%s", key)
        return None, False
    return None, True


async def write_cache(redis: Redis, key: str, items: list[NewsListItem]) -> None:
    try:
        await redis.set(key, _items.dump_json(items), ex=LIST_TTL)
    except (RedisError, OSError):
        logger.warning("新闻缓存写入失败，返回 MySQL 查询结果 key=%s", key)


async def list_news(
    session: AsyncSession, redis: Redis, query: NewsQuery
) -> Page[NewsListItem]:
    position = decode_cursor(query)
    key = None
    cached = None
    if query.keyword is None and position is None and query.page_size == 10:
        key = first_page_key(query.category_id)
        cached, can_write = await read_cache(redis, key)
        if not can_write:
            key = None

    async with transaction(session):
        if query.category_id is not None and not await news.category_enabled(
            session, query.category_id
        ):
            raise BusinessError(Error.CATEGORY_NOT_FOUND)
        if cached is not None:
            visible = await news.visible_positions(session, query)
            if [
                (str(r.id), r.category_id, r.published_at.replace(tzinfo=UTC))
                for r in visible
            ] == [(item.id, item.category_id, item.published_at) for item in cached]:
                return make_page(query, cached)
        rows = await news.list_news(session, query, position)

    items = to_items(rows)
    if key:
        # 保留多查的一条，命中时也能准确计算 has_more。
        await write_cache(redis, key, items)
    return make_page(query, items)


async def valid_hot_cache(session: AsyncSession, items: list[NewsListItem]) -> bool:
    if len(items) > news.HOT_LIMIT:
        return False
    if not items:
        return True
    expected = {int(item.id): item.category_id for item in items}
    ranking = [(item.view_count, int(item.id)) for item in items]
    if len(expected) != len(items) or ranking != sorted(ranking, reverse=True):
        return False
    return await news.visible_categories(session, list(expected)) == expected


async def hot_news(session: AsyncSession, redis: Redis) -> list[NewsListItem]:
    cached, can_write = await read_cache(redis, HOT_KEY)
    async with transaction(session):
        if cached is not None and await valid_hot_cache(session, cached):
            return cached
        # 发现下架、禁用或换分类时重新选取，补齐空出的名次。
        rows = await news.list_hot(session)
    items = to_items(rows)
    if can_write:
        await write_cache(redis, HOT_KEY, items)
    return items
