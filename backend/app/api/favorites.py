from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.params import NewsId
from app.db.session import get_session
from app.dependencies.auth import AuthenticatedUser, get_current_user
from app.schemas.favorites import FavoriteCount, FavoriteItem, FavoriteState
from app.schemas.response import ErrorResponse, Page, PageQuery, Success
from app.services.favorites import (
    add_favorite,
    count_favorites,
    list_favorites,
    remove_favorite,
)

router = APIRouter(prefix="/api/v1/users/me/favorites", tags=["我的收藏"])


@router.get(
    "",
    summary="获取我的收藏列表",
    responses={
        code: {"model": ErrorResponse} for code in (400, 401, 403, 422, 500, 503)
    },
)
async def get_favorites(
    query: Annotated[PageQuery, Query()],
    response: Response,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Success[Page[FavoriteItem]]:
    """按收藏时间倒序翻页。下架新闻保留收藏记录，仍可用 news_id 取消收藏。"""
    page = await list_favorites(session, user.id, query)
    response.headers["Cache-Control"] = "private, no-store"
    return Success[Page[FavoriteItem]](message="获取成功", data=page)


@router.get(
    "/count",
    summary="获取我的收藏数量",
    responses={code: {"model": ErrorResponse} for code in (401, 403, 500, 503)},
)
async def get_favorite_count(
    response: Response,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Success[FavoriteCount]:
    """统计当前账号的全部收藏，包含已下架但尚未移除的新闻。"""
    data = await count_favorites(session, user.id)
    response.headers["Cache-Control"] = "private, no-store"
    return Success[FavoriteCount](message="获取成功", data=data)


@router.put(
    "/{news_id}",
    summary="收藏新闻",
    responses={
        201: {
            "model": Success[FavoriteState],
            "description": "首次收藏",
            "headers": {
                "Location": {
                    "schema": {"type": "string"},
                    "description": "收藏资源路径",
                }
            },
        },
        **{code: {"model": ErrorResponse} for code in (401, 403, 404, 422, 500, 503)},
    },
)
async def put_favorite(
    news_id: NewsId,
    response: Response,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Success[FavoriteState]:
    """无需请求体。首次收藏返回 201，重复收藏返回 200，保留原收藏时间。"""
    # 结束认证查询打开的只读事务，交由收藏服务管理写入和冲突回滚。
    await session.rollback()
    state, created = await add_favorite(session, user.id, news_id)
    if created:
        response.status_code = 201
        response.headers["Location"] = f"{router.prefix}/{news_id}"
    return Success[FavoriteState](message="收藏成功", data=state)


@router.delete(
    "/{news_id}",
    summary="取消收藏新闻",
    responses={code: {"model": ErrorResponse} for code in (401, 403, 422, 500, 503)},
)
async def cancel_favorite(
    news_id: NewsId,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Success[FavoriteState]:
    """无需请求体。允许移除已下架新闻，重复取消或从未收藏均返回未收藏状态。"""
    await session.rollback()
    state = await remove_favorite(session, user.id, news_id)
    return Success[FavoriteState](message="取消收藏成功", data=state)
