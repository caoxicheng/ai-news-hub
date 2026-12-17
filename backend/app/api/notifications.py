from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.dependencies.auth import AuthenticatedUser, get_current_user
from app.schemas.notifications import (
    NotificationDetail,
    NotificationListItem,
    ReadAllResult,
    ReadState,
    UnreadCount,
)
from app.schemas.response import ErrorResponse, Page, PageQuery, Success
from app.services import notifications

router = APIRouter(
    prefix="/api/v1/users/me/notifications",
    tags=["消息通知"],
    responses={code: {"model": ErrorResponse} for code in (401, 403, 500, 503)},
)
User = Annotated[AuthenticatedUser, Depends(get_current_user)]
Session = Annotated[AsyncSession, Depends(get_session)]
NotificationId = Annotated[int, Path(gt=0, le=2**64 - 1)]
ITEM_ERRORS = {code: {"model": ErrorResponse} for code in (404, 422)}


@router.get(
    "",
    summary="获取消息列表",
    responses={code: {"model": ErrorResponse} for code in (400, 422)},
)
async def list_notifications(
    query: Annotated[PageQuery, Query()],
    response: Response,
    user: User,
    session: Session,
) -> Success[Page[NotificationListItem]]:
    """按创建时间、消息 ID 倒序分页，每条预览最多 80 个字符。"""
    page = await notifications.list_notifications(session, user.id, query)
    response.headers["Cache-Control"] = "private, no-store"
    return Success[Page[NotificationListItem]](message="获取成功", data=page)


@router.get("/unread-count", summary="获取未读消息数")
async def unread_count(
    response: Response, user: User, session: Session
) -> Success[UnreadCount]:
    data = await notifications.unread_count(session, user.id)
    response.headers["Cache-Control"] = "private, no-store"
    return Success[UnreadCount](message="获取成功", data=data)


@router.patch("/read-all", summary="全部标记为已读")
async def mark_all_read(user: User, session: Session) -> Success[ReadAllResult]:
    """返回本次实际更新的条数，操作后应刷新列表和未读数。"""
    await session.rollback()
    data = await notifications.mark_all_read(session, user.id)
    return Success[ReadAllResult](message="全部标记已读成功", data=data)


@router.get("/{id}", summary="获取消息详情", responses=ITEM_ERRORS)
async def get_notification(
    id: NotificationId, response: Response, user: User, session: Session
) -> Success[NotificationDetail]:
    """获取完整正文，不改变已读状态。"""
    data = await notifications.get_notification(session, user.id, id)
    response.headers["Cache-Control"] = "private, no-store"
    return Success[NotificationDetail](message="获取成功", data=data)


@router.patch("/{id}/read", summary="标记单条消息为已读", responses=ITEM_ERRORS)
async def mark_read(
    id: NotificationId, user: User, session: Session
) -> Success[ReadState]:
    """正文展示成功后调用，重复标记保留首次阅读时间。"""
    await session.rollback()
    data = await notifications.mark_read(session, user.id, id)
    return Success[ReadState](message="标记已读成功", data=data)


@router.delete("/{id}", summary="删除消息", responses={422: {"model": ErrorResponse}})
async def delete_notification(
    id: NotificationId, user: User, session: Session
) -> Success[None]:
    """仅删除本人的消息，记录不存在或不可见时也返回成功。"""
    await session.rollback()
    await notifications.delete_notification(session, user.id, id)
    return Success[None](message="删除成功", data=None)
