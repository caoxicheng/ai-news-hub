from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from app.core.errors import BusinessError, Error
from app.db.session import get_session
from app.dependencies.auth import AuthenticatedUser, get_current_user
from app.dependencies.csrf import CSRF_DOCS
from app.dependencies.rate_limit import check_limit
from app.schemas.auth import PasswordChange
from app.schemas.response import ErrorResponse, Success
from app.schemas.users import AvatarResponse, ProfileUpdate, UserProfile
from app.services.avatars import MAX_BYTES, update_avatar
from app.services.password_change import change_password
from app.services.users import get_profile, update_profile

router = APIRouter(prefix="/api/v1/users", tags=["用户"])


@router.get(
    "/me",
    summary="获取当前登录用户信息",
    responses={code: {"model": ErrorResponse} for code in (401, 403, 500, 503)},
)
async def get_me(
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Success[UserProfile]:
    """通过 Bearer 访问令牌确认身份，只返回本人的资料。"""
    profile = await get_profile(session, user.id)
    return Success[UserProfile](message="获取成功", data=profile)


@router.patch(
    "/me",
    summary="修改当前用户昵称",
    responses={code: {"model": ErrorResponse} for code in (401, 403, 422, 500, 503)},
)
async def patch_me(
    body: ProfileUpdate,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Success[UserProfile]:
    """只允许修改本人的昵称，返回更新后的完整资料。"""
    profile = await update_profile(session, user.id, user.auth_version, body.nickname)
    return Success[UserProfile](message="修改成功", data=profile)


async def avatar_stream(request: Request):
    # 与 Nginx 的请求体上限一致，为表单边界留出空间，也限制分块传输。
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > 6 * 1024 * 1024:
            raise BusinessError(Error.AVATAR_TOO_LARGE)
        yield chunk


async def read_avatar(request: Request) -> bytes:
    if (
        request.headers.get("content-type", "").split(";")[0].strip().lower()
        != "multipart/form-data"
    ):
        raise BusinessError(Error.VALIDATION)
    parser = MultiPartParser(
        request.headers, avatar_stream(request), max_files=1, max_fields=0
    )
    try:
        form = await parser.parse()
    except MultiPartException as exc:
        raise BusinessError(Error.VALIDATION) from exc
    try:
        file = form.get("file")
        if not isinstance(file, UploadFile):
            raise BusinessError(Error.VALIDATION)
        return await file.read(MAX_BYTES + 1)
    finally:
        await form.close()


@router.put(
    "/me/avatar",
    summary="上传或替换当前用户头像",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["file"],
                        "properties": {"file": {"type": "string", "format": "binary"}},
                    }
                }
            },
        }
    },
    responses={
        code: {"model": ErrorResponse}
        for code in (401, 403, 413, 415, 422, 429, 500, 503)
    },
)
async def put_avatar(
    request: Request,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Success[AvatarResponse]:
    """上传单张静态 JPEG、PNG 或 WebP，最多 5 MiB、1600 万像素，居中裁剪为正方形。"""
    # 先结束只读认证事务，上传和解码过程不占用 MySQL 连接。
    await session.rollback()
    state = request.app.state
    await check_limit(request, f"rate:avatar:{user.id}", state.avatar_limit)
    data = await read_avatar(request)
    path = await update_avatar(
        session, state.avatar_dir, user.id, user.auth_version, data
    )
    return Success[AvatarResponse](
        message="头像更新成功", data=AvatarResponse(avatar=path)
    )


@router.put(
    "/me/password",
    summary="修改登录密码",
    openapi_extra=CSRF_DOCS,
    responses={
        code: {"model": ErrorResponse} for code in (400, 401, 403, 422, 429, 500, 503)
    },
)
async def put_password(
    body: PasswordChange,
    request: Request,
    response: Response,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Success[None]:
    """原密码验证成功后更新密码，所有旧会话失效，需重新登录。"""
    # 结束认证的只读事务，后续业务独立管理读写事务。
    await session.rollback()
    state = request.app.state
    await check_limit(request, f"rate:password:{user.id}", state.password_change_limit)
    await change_password(session, state.sessions, user.id, user.auth_version, body)
    state.refresh_cookie.clear(response)
    return Success[None](message="密码修改成功，请重新登录", data=None)
