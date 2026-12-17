from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.params import NewsId
from app.db.session import get_session
from app.dependencies.auth import AuthenticatedUser, get_current_user
from app.schemas.history import BrowsingHistoryItem
from app.schemas.response import ErrorResponse, Page, PageQuery, Success
from app.services.history import clear_history, list_history, remove_history_item

router = APIRouter(prefix="/api/v1/users/me/history", tags=["浏览历史"])


@router.get(
    "",
    summary="获取我的浏览历史",
    responses={
        code: {"model": ErrorResponse} for code in (400, 401, 403, 422, 500, 503)
    },
)
async def get_history(
    query: Annotated[PageQuery, Query()],
    response: Response,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Success[Page[BrowsingHistoryItem]]:
    """按最近浏览时间倒序分页。关闭记录后仍可查看已有历史。下架新闻的 news 为 null。"""
    page = await list_history(session, user.id, query)
    response.headers["Cache-Control"] = "private, no-store"
    return Success[Page[BrowsingHistoryItem]](message="获取成功", data=page)


@router.delete(
    "/{news_id}",
    summary="删除单条浏览历史",
    responses={code: {"model": ErrorResponse} for code in (401, 403, 422, 500, 503)},
)
async def delete_history_item(
    news_id: NewsId,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Success[None]:
    """按新闻 ID 删除本人的浏览历史。新闻下架后仍可删除，记录不存在时也返回成功。"""
    await session.rollback()
    await remove_history_item(session, user.id, news_id)
    return Success[None](message="删除成功", data=None)


@router.delete(
    "",
    summary="清空我的浏览历史",
    responses={code: {"model": ErrorResponse} for code in (401, 403, 500, 503)},
)
async def clear_my_history(
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Success[None]:
    """清空当前账号的全部浏览历史，保留收藏、新闻阅读量和历史记录开关。"""
    await session.rollback()
    await clear_history(session, user.id)
    return Success[None](message="清空成功", data=None)
