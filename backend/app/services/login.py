from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BusinessError, Error
from app.core.passwords import verify_password
from app.core.tokens import AccessTokens
from app.db.session import transaction
from app.models import User
from app.repositories import users
from app.schemas.auth import BasicUser, LoginRequest, TokenResponse
from app.services.sessions import Session, SessionStore

# 随机生成的占位哈希。查无账号时也做一次相同成本的验证。
_DUMMY_HASH = (
    "$argon2id$v=19$m=65536,t=3,p=1$fSSbr8Qds0llUEwxnAxt6g$"
    "Cy0EI12DNDwbDmmYKc/iHoHOs+8wBM8i9+dnEIXbnQs"
)


@asynccontextmanager
async def login_user(
    session: AsyncSession,
    body: LoginRequest,
    sessions: SessionStore,
    tokens: AccessTokens,
) -> AsyncIterator[tuple[TokenResponse, SecretStr, int]]:
    async with transaction(session):
        user = await users.find_for_login(session, body.username)

    # 验密期间释放数据库连接。
    valid = await verify_password(
        body.password.get_secret_value(), user.password_hash if user else _DUMMY_HASH
    )
    if not user or not valid or user.status != 1:
        raise BusinessError(Error.INVALID_CREDENTIALS)

    login, refresh = await sessions.create(user.id, user.auth_version)
    completed = False
    try:
        data = issue_token_response(user, login, tokens)
        # 路由先准备 Cookie，提交成功后才能发送响应。
        yield data, refresh, login.expires_at
        async with transaction(session):
            if not await users.record_login(session, user):
                raise BusinessError(Error.INVALID_CREDENTIALS)
        completed = True
    finally:
        if not completed:
            await sessions.revoke(login.sid)


def issue_token_response(
    user: User, login: Session, tokens: AccessTokens
) -> TokenResponse:
    access, ttl = tokens.issue(
        user_id=user.id,
        sid=login.sid,
        auth_version=user.auth_version,
        session_expires_at=login.expires_at,
    )
    return TokenResponse(
        access_token=access,
        expires_in=ttl,
        user=BasicUser(
            id=str(user.id),
            username=user.username,
            nickname=user.nickname,
            avatar=user.avatar,
        ),
    )
