from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import URL
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from app.core.config import Settings


class DatabaseUnavailable(Exception):
    """数据库未配置或暂时无法访问。"""


def build_engine(settings: Settings) -> AsyncEngine:
    if not settings.mysql_password:
        raise DatabaseUnavailable
    url = URL.create(
        "mysql+aiomysql",
        username=settings.mysql_user,
        password=settings.mysql_password.get_secret_value(),
        host=settings.mysql_host,
        port=settings.mysql_port,
        database=settings.mysql_database,
        query={"charset": "utf8mb4"},
    )
    return create_async_engine(
        url,
        pool_pre_ping=True,
        pool_timeout=3,
        connect_args={
            "connect_timeout": 3,
            "init_command": "SET SESSION time_zone = '+00:00'",
        },
        hide_parameters=True,
    )


async def get_optional_session(request: Request) -> AsyncIterator[AsyncSession | None]:
    """按请求共享会话，仅在执行 SQL 时取连接。"""
    factory = request.app.state.session_factory
    if factory is None:
        yield None
        return
    # 这里只管理会话生命周期，业务层决定何时提交事务。
    async with factory() as session:
        yield session


async def get_session(
    session: Annotated[AsyncSession | None, Depends(get_optional_session)],
) -> AsyncSession:
    if session is None:
        raise DatabaseUnavailable
    return session
