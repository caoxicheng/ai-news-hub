from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BusinessError, Error
from app.core.tokens import AccessTokens
from app.db.session import DatabaseUnavailable, transaction
from app.models import User
from app.schemas.auth import TokenResponse
from app.services.login import issue_token_response
from app.services.sessions import SessionStore


async def refresh_session(
    session: AsyncSession | None,
    current: SecretStr,
    sessions: SessionStore,
    tokens: AccessTokens,
) -> tuple[TokenResponse, SecretStr, int]:
    login = await sessions.for_refresh(current)
    if session is None:
        raise DatabaseUnavailable
    async with transaction(session):
        user = await session.get(User, login.user_id)

    if user is None or user.auth_version != login.auth_version or user.status != 1:
        await sessions.revoke(login.sid)
        if user is not None and user.status != 1:
            raise BusinessError(Error.ACCOUNT_DISABLED)
        raise BusinessError(Error.INVALID_REFRESH)

    # 先准备响应，避免签发失败时消耗仍然有效的刷新凭证。
    try:
        data = issue_token_response(user, login, tokens)
    except BusinessError as exc:
        if exc.error == Error.SESSION_EXPIRED:
            raise BusinessError(Error.INVALID_REFRESH) from None
        raise
    replacement = await sessions.rotate(login, current)
    return data, replacement, login.expires_at
