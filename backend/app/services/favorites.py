import re
from datetime import UTC
from typing import Literal

from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BusinessError, Error
from app.db.session import DatabaseUnavailable, transaction
from app.repositories import favorites
from app.schemas.favorites import FavoriteCount, FavoriteItem, FavoriteState
from app.schemas.response import Page, PageQuery
from app.services.cursors import UTC_SECONDS, Cursor
from app.services.news import to_item


class FavoriteCursor(Cursor):
    scope: Literal["favorites"]
    user_id: int
    created_at: str


async def count_favorites(session: AsyncSession, user_id: int) -> FavoriteCount:
    try:
        count = await favorites.count_favorites(session, user_id)
    except (OperationalError, PoolTimeout, OSError) as exc:
        raise DatabaseUnavailable from exc
    return FavoriteCount(count=count)


async def list_favorites(
    session: AsyncSession, user_id: int, query: PageQuery
) -> Page[FavoriteItem]:
    position = None
    if query.cursor is not None:
        cursor = FavoriteCursor.decode(query.cursor)
        if cursor.user_id != user_id:
            raise BusinessError(Error.INVALID_CURSOR)
        position = cursor.position(cursor.created_at)

    try:
        rows = await favorites.list_favorites(
            session, user_id, query.page_size, position
        )
    except (OperationalError, PoolTimeout, OSError) as exc:
        raise DatabaseUnavailable from exc

    items = [
        FavoriteItem(
            id=str(row.favorite_id),
            news_id=str(row.news_id),
            favorited_at=row.created_at.replace(tzinfo=UTC),
            is_available=row.id is not None,
            news=to_item(row) if row.id is not None else None,
        )
        for row in rows[: query.page_size]
    ]
    has_more = len(rows) > query.page_size
    next_cursor = None
    if has_more:
        last = items[-1]
        next_cursor = FavoriteCursor(
            scope="favorites",
            user_id=user_id,
            id=int(last.id),
            created_at=last.favorited_at.strftime(UTC_SECONDS),
        ).encode()
    return Page[FavoriteItem](
        items=items,
        page_size=query.page_size,
        has_more=has_more,
        next_cursor=next_cursor,
    )


async def add_favorite(
    session: AsyncSession, user_id: int, news_id: int
) -> tuple[FavoriteState, bool]:
    try:
        async with transaction(session):
            if not await favorites.lock_published_news(session, news_id):
                raise BusinessError(Error.NEWS_NOT_FOUND)
            timestamp = await favorites.insert_favorite(session, user_id, news_id)
        created = True
    except IntegrityError as exc:
        # 只处理收藏联合唯一键冲突。原事务已回滚，重新查询首次收藏时间。
        args = exc.orig.args
        if (
            len(args) < 2
            or args[0] != 1062
            or not re.search(r"'(?:[^']+\.)?uk_favorites_user_news'$", str(args[1]))
        ):
            raise
        async with transaction(session):
            if not await favorites.lock_published_news(session, news_id):
                raise BusinessError(Error.NEWS_NOT_FOUND) from None
            timestamp = await favorites.favorited_at(session, user_id, news_id)
            if timestamp is None:
                raise BusinessError(Error.UNAVAILABLE) from None
        created = False

    state = FavoriteState(
        news_id=str(news_id),
        is_favorited=True,
        favorited_at=timestamp.replace(tzinfo=UTC),
    )
    return state, created


async def remove_favorite(
    session: AsyncSession, user_id: int, news_id: int
) -> FavoriteState:
    async with transaction(session):
        await favorites.delete_favorite(session, user_id, news_id)
    # 删除零行也符合未收藏的目标状态。
    return FavoriteState(news_id=str(news_id), is_favorited=False, favorited_at=None)
