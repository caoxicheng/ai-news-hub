"""访问令牌认证。只有完全未提交凭证的请求可作为游客。"""

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BusinessError, Error
from app.db.session import DatabaseUnavailable, get_optional_session
from app.models import User

bearer = HTTPBearer(auto_error=False, bearerFormat="JWT")


@dataclass(frozen=True)
class AuthenticatedUser:
    """仅向业务层传递已经验证的用户身份。"""

    id: int
    auth_version: int


async def get_optional_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    session: Annotated[AsyncSession | None, Depends(get_optional_session)],
) -> AuthenticatedUser | None:
    headers = request.headers.getlist("authorization")
    if not headers:
        return None
    if len(headers) != 1 or credentials is None:
        raise BusinessError(Error.INVALID_TOKEN)

    tokens = request.app.state.access_tokens
    if tokens is None:
        raise BusinessError(Error.UNAVAILABLE)
    claims = tokens.verify(credentials.credentials)
    login = await request.app.state.sessions.validate_access(claims)

    if session is None:
        raise DatabaseUnavailable
    # 仅查询身份判定所需字段，不加载密码哈希或个人资料。
    statement = select(User.id, User.status, User.auth_version).where(
        User.id == login.user_id
    )
    try:
        user = (await session.execute(statement)).one_or_none()
    except (OperationalError, PoolTimeout, OSError) as exc:
        raise DatabaseUnavailable from exc
    if user is None:
        raise BusinessError(Error.SESSION_EXPIRED)
    if user.status != 1:
        raise BusinessError(Error.ACCOUNT_DISABLED)
    if user.auth_version != claims.auth_version:
        raise BusinessError(Error.SESSION_EXPIRED)
    return AuthenticatedUser(id=user.id, auth_version=user.auth_version)


async def get_current_user(
    user: Annotated[AuthenticatedUser | None, Depends(get_optional_user)],
) -> AuthenticatedUser:
    if user is None:
        raise BusinessError(Error.LOGIN_REQUIRED)
    return user
