from hashlib import sha256
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.refresh_cookie import COOKIE_NAME
from app.core.errors import BusinessError, Error
from app.db.session import get_optional_session, get_session
from app.schemas.auth import (
    LoginRequest,
    RegisteredUser,
    RegisterRequest,
    TokenResponse,
)
from app.schemas.response import ErrorResponse, Success
from app.services.login import login_user
from app.services.refresh import refresh_session
from app.services.registration import register_user
from app.services.sessions import redis_errors

router = APIRouter(prefix="/api/v1/auth", tags=["认证"])

# 运行时由全局 CSRF 依赖校验，这里仅向 Swagger 声明请求头。
_CSRF_DOCS = {
    "parameters": [
        {
            "in": "header",
            "name": "X-CSRF-Protection",
            "required": True,
            "schema": {"type": "string", "enum": ["1"], "default": "1"},
        }
    ]
}

# 固定窗口。计数和过期在同一脚本完成，避免产生永久计数器。
_RATE_LIMIT = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('EXPIRE', KEYS[1], 60) end
if count > tonumber(ARGV[1]) then return math.max(1, redis.call('TTL', KEYS[1])) end
return 0
"""


async def check_limit(request: Request, key: str, limit: int) -> None:
    with redis_errors():
        seconds = await request.app.state.redis.eval(_RATE_LIMIT, 1, key, limit)
    if seconds:
        raise BusinessError(Error.RATE_LIMITED, retry_after=seconds)


async def limit_registration(request: Request) -> None:
    ip = request.client.host if request.client else "unknown"
    await check_limit(request, f"rate:register:{ip}", request.app.state.register_limit)


@router.post(
    "/register",
    status_code=201,
    summary="注册账号",
    dependencies=[Depends(limit_registration)],
    responses={
        code: {"model": ErrorResponse} for code in (400, 409, 422, 429, 500, 503)
    },
)
async def register(
    body: RegisterRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Success[RegisteredUser]:
    """创建账号、默认设置和欢迎消息。注册成功后需单独登录。"""
    user = await register_user(session, body)
    return Success[RegisteredUser](message="注册成功", data=user)


@router.post(
    "/login",
    summary="用户名密码登录",
    openapi_extra=_CSRF_DOCS,
    responses={
        code: {"model": ErrorResponse} for code in (400, 403, 422, 429, 500, 503)
    },
)
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Success[TokenResponse]:
    """需要可信 Origin 和 X-CSRF-Protection: 1。刷新令牌仅写入 HttpOnly Cookie。"""
    state = request.app.state
    if state.access_tokens is None:
        raise BusinessError(Error.UNAVAILABLE)
    ip = request.client.host if request.client else "unknown"
    account = sha256(body.username.encode()).hexdigest()
    await check_limit(request, f"rate:login:ip:{ip}", state.login_ip_limit)
    await check_limit(
        request, f"rate:login:account:{account}", state.login_account_limit
    )

    async with login_user(session, body, state.sessions, state.access_tokens) as result:
        data, refresh, deadline = result
        state.refresh_cookie.set(response, refresh, session_expires_at=deadline)
        return Success[TokenResponse](message="登录成功", data=data)


@router.post(
    "/refresh",
    summary="刷新访问令牌",
    openapi_extra=_CSRF_DOCS,
    responses={code: {"model": ErrorResponse} for code in (400, 403, 500, 503)},
)
async def refresh(
    request: Request,
    response: Response,
    session: Annotated[AsyncSession | None, Depends(get_optional_session)],
) -> Success[TokenResponse]:
    """浏览器携带 refresh_token Cookie 和可信 Origin，前端设置 X-CSRF-Protection: 1。无需访问令牌。"""
    raw = request.cookies.get(COOKIE_NAME)
    if not raw:
        raise BusinessError(Error.INVALID_REFRESH)
    state = request.app.state
    if state.access_tokens is None:
        raise BusinessError(Error.UNAVAILABLE)
    data, replacement, deadline = await refresh_session(
        session, SecretStr(raw), state.sessions, state.access_tokens
    )
    state.refresh_cookie.set(response, replacement, session_expires_at=deadline)
    return Success[TokenResponse](message="刷新成功", data=data)


@router.post(
    "/logout",
    summary="退出当前登录会话",
    openapi_extra=_CSRF_DOCS,
    responses={code: {"model": ErrorResponse} for code in (403, 500, 503)},
)
async def logout(request: Request, response: Response) -> Success[None]:
    """使用刷新 Cookie 撤销当前会话。无需访问令牌，重复退出仍返回成功。"""
    state = request.app.state
    raw = request.cookies.get(COOKIE_NAME)
    if raw:
        # Redis 异常时保留 Cookie，客户端可重试撤销。
        await state.sessions.logout(SecretStr(raw))
    state.refresh_cookie.clear(response)
    return Success[None](message="退出登录成功", data=None)
