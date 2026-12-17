from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api.health import router as health_router
from app.core.config import Settings
from app.core.handlers import register_handlers
from app.db.redis import build_redis
from app.db.session import build_engine


def create_app(settings: Settings) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with AsyncExitStack() as stack:
            app.state.redis = build_redis(settings)
            stack.push_async_callback(app.state.redis.aclose)

            app.state.session_factory = None
            if settings.mysql_password:
                engine = build_engine(settings)
                stack.push_async_callback(engine.dispose)
                app.state.session_factory = async_sessionmaker(
                    engine, expire_on_commit=False
                )
            yield

    app = FastAPI(
        title=settings.app_name,
        debug=settings.debug,
        version="0.1.0",
        description="分别检查应用存活状态、MySQL 和 Redis 连接。",
        lifespan=lifespan,
    )

    register_handlers(app)
    app.include_router(health_router)
    return app


app = create_app(Settings())
