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
