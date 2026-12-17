"""公开新闻分类使用旁路缓存，Redis 故障时直接读取 MySQL。"""

import logging

from pydantic import TypeAdapter, ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import DatabaseUnavailable, transaction
from app.repositories import categories
from app.schemas.categories import CategoryItem

CATEGORY_KEY = "news:categories"
CATEGORY_TTL = 24 * 60 * 60
_items = TypeAdapter(list[CategoryItem])
logger = logging.getLogger(__name__)


async def list_categories(
    session: AsyncSession | None, redis: Redis
) -> list[CategoryItem]:
    can_write = True
    try:
        cached = await redis.get(CATEGORY_KEY)
        if cached is not None:
            return _items.validate_json(cached)
    except (ValidationError, UnicodeDecodeError):
        logger.warning("分类缓存格式无效，重新查询")
    except (RedisError, OSError):
        # 读超时后不再等待第二次 Redis 请求。
        can_write = False
        logger.warning("分类缓存不可用，回源 MySQL")

    if session is None:
        raise DatabaseUnavailable
    async with transaction(session):
        rows = await categories.list_enabled(session)
    items = [CategoryItem(id=row.id, name=row.name) for row in rows]

    if can_write:
        try:
            await redis.set(CATEGORY_KEY, _items.dump_json(items), ex=CATEGORY_TTL)
        except (RedisError, OSError):
            logger.warning("分类缓存写入失败，返回 MySQL 查询结果")
    return items
