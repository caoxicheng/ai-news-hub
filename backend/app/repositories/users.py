from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Notification, User, UserSettings


async def insert_user(session: AsyncSession, username: str, password_hash: str) -> User:
    user = User(username=username, nickname=username, password_hash=password_hash)
    session.add(user)
    await session.flush()
    # MySQL 自增 ID 已可用，数据库生成的创建时间需显式读回。
    await session.refresh(user, attribute_names=["created_at"])
    return user


def add_default_settings(session: AsyncSession, user_id: int) -> None:
    session.add(UserSettings(user_id=user_id))


def add_welcome_message(session: AsyncSession, user_id: int) -> None:
    session.add(
        Notification(
            user_id=user_id,
            type=1,
            title="欢迎加入 AI掘金头条",
            content="你可以收藏感兴趣的新闻，在个人中心查看收藏和浏览历史。",
        )
    )


async def find_for_login(session: AsyncSession, username: str) -> User | None:
    return await session.scalar(select(User).where(User.username == username))


async def record_login(session: AsyncSession, user: User) -> bool:
    # 校验密码期间账号可能已被禁用或改密，写入时再次核对。
    result = await session.execute(
        update(User)
        .where(
            User.id == user.id, User.status == 1, User.auth_version == user.auth_version
        )
        .values(last_login_at=func.utc_timestamp())
    )
    return result.rowcount == 1


async def find_profile(session: AsyncSession, user_id: int):
    statement = select(
        User.id,
        User.username,
        User.nickname,
        User.avatar,
        User.email,
        User.phone,
        User.created_at,
        User.last_login_at,
    ).where(User.id == user_id)
    return (await session.execute(statement)).one_or_none()


async def update_nickname(
    session: AsyncSession, user_id: int, auth_version: int, nickname: str
) -> bool:
    # 写入时再次核对状态和版本，避免认证后账号已被禁用或改密。
    result = await session.execute(
        update(User)
        .where(User.id == user_id, User.status == 1, User.auth_version == auth_version)
        .values(nickname=nickname)
    )
    return result.rowcount == 1


async def replace_avatar(
    session: AsyncSession, user_id: int, auth_version: int, path: str
):
    statement = (
        select(User.avatar)
        .where(User.id == user_id, User.status == 1, User.auth_version == auth_version)
        .with_for_update()
    )
    row = (await session.execute(statement)).one_or_none()
    if row is None:
        return None
    await session.execute(update(User).where(User.id == user_id).values(avatar=path))
    return row


async def avatar_in_use(
    session: AsyncSession, path: str, pending_user_id: int | None
) -> bool:
    if pending_user_id is not None:
        # 提交结果未知时，先等原写事务释放行锁，再读取最新引用。
        await session.execute(
            select(User.id).where(User.id == pending_user_id).with_for_update()
        )
    return (
        await session.scalar(select(User.id).where(User.avatar == path).limit(1))
        is not None
    )


async def get_password_hash(
    session: AsyncSession, user_id: int, auth_version: int
) -> str | None:
    return await session.scalar(
        select(User.password_hash).where(
            User.id == user_id, User.status == 1, User.auth_version == auth_version
        )
    )


async def update_password(
    session: AsyncSession, user_id: int, auth_version: int, password_hash: str
) -> bool:
    # 两次请求即使都验证了原密码，也只有一个能更新同一版本。
    result = await session.execute(
        update(User)
        .where(User.id == user_id, User.status == 1, User.auth_version == auth_version)
        .values(password_hash=password_hash, auth_version=User.auth_version + 1)
    )
    return result.rowcount == 1


def add_password_notice(session: AsyncSession, user_id: int) -> None:
    session.add(
        Notification(
            user_id=user_id,
            type=2,
            title="登录密码已修改",
            content="你的登录密码已修改，所有设备需重新登录。如非本人操作，请立即检查账号安全。",
        )
    )
