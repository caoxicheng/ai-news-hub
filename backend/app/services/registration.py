from datetime import UTC

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BusinessError, Error
from app.core.passwords import hash_password
from app.db.session import transaction
from app.repositories import users
from app.schemas.auth import RegisteredUser, RegisterRequest


async def register_user(session: AsyncSession, body: RegisterRequest) -> RegisteredUser:
    password_hash = await hash_password(body.password.get_secret_value())
    try:
        async with transaction(session):
            user = await users.insert_user(session, body.username, password_hash)
            users.add_default_settings(session, user.id)
            users.add_welcome_message(session, user.id)
            result = RegisteredUser(
                id=str(user.id),
                username=user.username,
                nickname=user.nickname,
                avatar=user.avatar,
                created_at=user.created_at.replace(tzinfo=UTC),
            )
    except IntegrityError as exc:
        # 只有用户名唯一索引冲突才属于重复注册。
        args = exc.orig.args
        if len(args) >= 2 and args[0] == 1062 and "uk_users_username" in str(args[1]):
            raise BusinessError(Error.USERNAME_TAKEN) from None
        raise
    return result
