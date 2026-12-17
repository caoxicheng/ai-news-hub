import logging
from datetime import UTC

from pydantic import TypeAdapter, ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BusinessError, Error
from app.db.session import transaction
from app.repositories import news
from app.schemas.news import NewsDetail, NewsListItem, NewsQuery, PublicArticle
from app.schemas.response import Page
from app.services.news_cursor import decode_cursor, encode_cursor

logger = logging.getLogger(__name__)
HOT_KEY = "news:hot"
LIST_TTL = 300
DETAIL_TTL = 1800
RELATED_TTL = 900
_items = TypeAdapter(list[NewsListItem])
_article = TypeAdapter(PublicArticle)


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


def public_fields(row) -> dict:
    return {
        "id": str(row.id),
        "category_id": row.category_id,
        "title": row.title,
        "summary": row.summary,
        "cover_images": row.cover_images,
        "source": row.source,
        "published_at": row.published_at.replace(tzinfo=UTC),
    }


def to_item(row) -> NewsListItem:
    return NewsListItem(**public_fields(row), view_count=row.view_count)


def to_items(rows) -> list[NewsListItem]:
    return [to_item(row) for row in rows]


async def read_cache[T](
    redis: Redis, key: str, adapter: TypeAdapter[T]
) -> tuple[T | None, bool]:
    """返回公共数据及本次是否适合写回，读超时后避免再次等待 Redis。"""
    try:
        raw = await redis.get(key)
        if raw is not None:
            return adapter.validate_json(raw), True
    except (ValidationError, UnicodeDecodeError):
        logger.warning("新闻缓存格式无效，重新查询 key=%s", key)
    except (RedisError, OSError):
        logger.warning("新闻缓存不可用，回源 MySQL key=%s", key)
        return None, False
    return None, True


async def write_cache(redis: Redis, key: str, data: bytes, ttl: int) -> None:
    try:
        await redis.set(key, data, ex=ttl)
    except (RedisError, OSError):
        logger.warning("新闻缓存写入失败，返回 MySQL 查询结果 key=%s", key)


async def matches_positions(
    session: AsyncSession, statement, cached: list[NewsListItem]
) -> bool:
    visible = await news.visible_positions(session, statement)
    return [
        (str(r.id), r.category_id, r.published_at.replace(tzinfo=UTC)) for r in visible
    ] == [(item.id, item.category_id, item.published_at) for item in cached]


async def list_news(
    session: AsyncSession, redis: Redis, query: NewsQuery
) -> Page[NewsListItem]:
    position = decode_cursor(query)
    key = None
    cached = None
    if query.keyword is None and position is None and query.page_size == 10:
        key = first_page_key(query.category_id)
        cached, can_write = await read_cache(redis, key, _items)
        if not can_write:
            key = None

    async with transaction(session):
        if query.category_id is not None and not await news.category_enabled(
            session, query.category_id
        ):
            raise BusinessError(Error.CATEGORY_NOT_FOUND)
        statement = news.list_statement(query, position)
        if cached is not None and await matches_positions(session, statement, cached):
            return make_page(query, cached)
        rows = await news.list_news(session, statement)

    items = to_items(rows)
    if key:
        # 保留多查的一条，命中时也能准确计算 has_more。
        await write_cache(redis, key, _items.dump_json(items), LIST_TTL)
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
    cached, can_write = await read_cache(redis, HOT_KEY, _items)
    async with transaction(session):
        if cached is not None and await valid_hot_cache(session, cached):
            return cached
        # 发现下架、禁用或换分类时重新选取，补齐空出的名次。
        rows = await news.list_hot(session)
    items = to_items(rows)
    if can_write:
        await write_cache(redis, HOT_KEY, _items.dump_json(items), LIST_TTL)
    return items


async def get_detail(
    session: AsyncSession, redis: Redis, news_id: int, user_id: int | None
) -> NewsDetail:
    key = f"news:detail:{news_id}"
    article, can_write = await read_cache(redis, key, _article)
    if article is not None and article.id != str(news_id):
        article = None
    cache_miss = article is None
    async with transaction(session):
        if article is None:
            row = await news.published_article(session, news_id)
            if row is None:
                raise BusinessError(Error.NEWS_NOT_FOUND)
            article = PublicArticle(**public_fields(row), content=row.content)
            count = row.view_count
        else:
            # 即使正文缓存命中，也必须核对是否下架，并获取实时阅读量。
            count = await news.published_view_count(session, news_id)
            if count is None:
                raise BusinessError(Error.NEWS_NOT_FOUND)
        favorited = user_id is not None and await news.is_favorited(
            session, user_id, news_id
        )

    if cache_miss and can_write:
        await write_cache(redis, key, _article.dump_json(article), DETAIL_TTL)
    return NewsDetail(**article.model_dump(), view_count=count, is_favorited=favorited)


async def related_news(
    session: AsyncSession, redis: Redis, news_id: int
) -> list[NewsListItem]:
    key = f"news:related:{news_id}"
    cached, can_write = await read_cache(redis, key, _items)
    async with transaction(session):
        source = await news.related_source(session, news_id)
        if source is None:
            raise BusinessError(Error.NEWS_NOT_FOUND)
        if not source.is_enabled:
            return []
        statement = news.related_statement(source.category_id, news_id)
        if cached is not None and await matches_positions(session, statement, cached):
            return cached
        rows = await news.list_news(session, statement)

    items = to_items(rows)
    if can_write:
        await write_cache(redis, key, _items.dump_json(items), RELATED_TTL)
    return items
