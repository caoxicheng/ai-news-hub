from typing import Annotated

from fastapi import APIRouter, Depends, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.dependencies.auth import AuthenticatedUser, get_current_user
from app.schemas.response import ErrorResponse, Success
from app.schemas.settings import SettingsResponse, SettingsUpdate
from app.services.settings import get_settings, update_settings

router = APIRouter(
    prefix="/api/v1/users/me/settings",
    tags=["用户设置"],
    responses={code: {"model": ErrorResponse} for code in (401, 403, 500, 503)},
)


@router.get("", summary="获取我的设置")
async def get_my_settings(
    response: Response,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Success[SettingsResponse]:
    data = await get_settings(session, user.id)
    response.headers["Cache-Control"] = "private, no-store"
    return Success[SettingsResponse](message="获取成功", data=data)


@router.patch("", summary="修改我的设置", responses={422: {"model": ErrorResponse}})
async def patch_my_settings(
    body: SettingsUpdate,
    response: Response,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Success[SettingsResponse]:
    """至少提交一个布尔开关，未提交的开关保持原值。关闭后保留已有记录。"""
    await session.rollback()
    data = await update_settings(session, user.id, body)
    response.headers["Cache-Control"] = "private, no-store"
    return Success[SettingsResponse](message="设置修改成功", data=data)
