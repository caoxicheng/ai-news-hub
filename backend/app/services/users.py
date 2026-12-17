from datetime import UTC

from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BusinessError, Error
from app.db.session import DatabaseUnavailable
from app.repositories import users
from app.schemas.users import UserProfile


async def get_profile(session: AsyncSession, user_id: int) -> UserProfile:
    # 认证查询已开启事务，读取资料复用同一会话。
    try:
        user = await users.find_profile(session, user_id)
    except (OperationalError, PoolTimeout, OSError) as exc:
        raise DatabaseUnavailable from exc
    if user is None:
        raise BusinessError(Error.SESSION_EXPIRED)
    return UserProfile(
        id=str(user.id),
        username=user.username,
        nickname=user.nickname,
        avatar=user.avatar,
        email=user.email,
        phone=user.phone,
        created_at=user.created_at.replace(tzinfo=UTC),
        last_login_at=user.last_login_at.replace(tzinfo=UTC)
        if user.last_login_at
        else None,
    )


async def update_profile(
    session: AsyncSession, user_id: int, auth_version: int, nickname: str
) -> UserProfile:
    # 认证已开启事务，回读并构建完整资料后统一提交。异常时请求会话关闭并回滚。
    try:
        if not await users.update_nickname(session, user_id, auth_version, nickname):
            raise BusinessError(Error.SESSION_EXPIRED)
        profile = await get_profile(session, user_id)
        await session.commit()
    except (OperationalError, PoolTimeout, OSError) as exc:
        raise DatabaseUnavailable from exc
    return profile
