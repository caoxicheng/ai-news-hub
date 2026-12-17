import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BusinessError, Error
from app.core.passwords import hash_password, verify_password
from app.db.session import transaction
from app.repositories import users
from app.schemas.auth import PasswordChange
from app.services.sessions import SessionStore

logger = logging.getLogger(__name__)


async def change_password(
    session: AsyncSession,
    sessions: SessionStore,
    user_id: int,
    auth_version: int,
    body: PasswordChange,
) -> None:
    async with transaction(session):
        current = await users.get_password_hash(session, user_id, auth_version)
    if current is None:
        raise BusinessError(Error.SESSION_EXPIRED)

    # 两次 Argon2 运算均在事务外执行，避免长期占用数据库连接。
    old = body.old_password.get_secret_value()
    new = body.new_password.get_secret_value()
    if not await verify_password(old, current):
        raise BusinessError(Error.WRONG_PASSWORD)
    if old == new:
        raise BusinessError(Error.PASSWORD_UNCHANGED)
    password_hash = await hash_password(new)

    async with transaction(session):
        if not await users.update_password(
            session, user_id, auth_version, password_hash
        ):
            raise BusinessError(Error.SESSION_EXPIRED)
        users.add_password_notice(session, user_id)

    # 提交后的版本校验已经使旧凭证失效，清理失败不能误报改密失败。
    try:
        await sessions.revoke_older_versions(user_id, auth_version + 1)
    except BusinessError as exc:
        if exc.error != Error.UNAVAILABLE:
            raise
        logger.warning("密码已更新，旧会话清理未完成 user_id=%s", user_id)
