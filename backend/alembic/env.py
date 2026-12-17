"""复用应用连接配置，离线生成 SQL 时无需密码。"""

import asyncio
from logging.config import fileConfig

from sqlalchemy import Connection

from alembic import context
from app.core.config import Settings
from app.db.session import build_engine
from app.models import Base

config = context.config
if config.config_file_name:
    fileConfig(config.config_file_name, disable_existing_loggers=False)


def run_migrations(connection: Connection | None = None) -> None:
    context.configure(
        connection=connection,
        dialect_name="mysql",
        target_metadata=Base.metadata,
        literal_binds=connection is None,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_online() -> None:
    settings = Settings()
    if not settings.mysql_password:
        raise RuntimeError("请先配置 AI_NEWS_MYSQL_PASSWORD")
    engine = build_engine(settings)
    try:
        async with engine.connect() as connection:
            await connection.run_sync(run_migrations)
    finally:
        await engine.dispose()


if context.is_offline_mode():
    run_migrations()
else:
    asyncio.run(run_online())
