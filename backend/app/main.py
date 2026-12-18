from contextlib import AsyncExitStack, asynccontextmanager

import httpx
from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.ai.client import Clients
from app.api.auth import router as auth_router
from app.api.categories import router as categories_router
from app.api.chats import router as chats_router
from app.api.favorites import router as favorites_router
from app.api.health import router as health_router
from app.api.history import router as history_router
from app.api.news import router as news_router
from app.api.notifications import router as notifications_router
from app.api.refresh_cookie import RefreshCookie
from app.api.settings import router as settings_router
from app.api.users import router as users_router
from app.core.config import BACKEND_DIR, Settings
from app.core.handlers import register_handlers
from app.core.tokens import AccessTokens
from app.db.redis import build_redis
from app.db.session import build_engine
from app.dependencies.csrf import require_trusted_origin
from app.services.sessions import SessionStore


def create_app(settings: Settings) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with AsyncExitStack() as stack:
            http = await stack.enter_async_context(
                httpx.AsyncClient(trust_env=False, timeout=60)
            )
            app.state.ai = Clients(settings, http)
            settings.avatar_dir.mkdir(parents=True, exist_ok=True)
            app.state.redis = build_redis(settings)
            stack.push_async_callback(app.state.redis.aclose)
            app.state.sessions = SessionStore(app.state.redis)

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
        description="AI掘金头条 H5 接口与服务健康检查。",
        lifespan=lifespan,
        dependencies=[Depends(require_trusted_origin)],
    )

    app.state.trusted_origins = settings.trusted_origins
    app.state.avatar_dir = settings.avatar_dir
    app.state.password_change_limit = settings.password_change_limit
    app.state.view_limit = settings.view_limit
    app.state.avatar_limit = settings.avatar_limit
    app.mount(
        "/uploads/avatars",
        StaticFiles(directory=settings.avatar_dir, check_dir=False),
        name="avatars",
    )
    # 开发时可直接打开新闻插图；生产镜像由 Nginx 提供前端静态资源。
    news_images = BACKEND_DIR.parent / "frontend/public/images/news"
    if news_images.is_dir():
        app.mount(
            "/images/news", StaticFiles(directory=news_images), name="news_images"
        )
    app.state.register_limit = settings.register_limit
    app.state.login_ip_limit = settings.login_ip_limit
    app.state.login_account_limit = settings.login_account_limit
    app.state.access_tokens = (
        AccessTokens(settings.jwt_secret) if settings.jwt_secret else None
    )
    app.state.refresh_cookie = RefreshCookie(
        secure=settings.cookie_secure, samesite=settings.cookie_samesite
    )
    register_handlers(app)
    if settings.cors_enabled:
        # 放在异常处理中间件外层，前端也能读取 401、403 和 500 的响应。
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.trusted_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
            allow_headers=["Authorization", "Content-Type", "X-CSRF-Protection"],
            expose_headers=[
                "X-Request-ID",
                "Retry-After",
                "WWW-Authenticate",
                "Location",
            ],
        )
    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(users_router)
    app.include_router(chats_router)
    app.include_router(favorites_router)
    app.include_router(history_router)
    app.include_router(notifications_router)
    app.include_router(settings_router)
    app.include_router(categories_router)
    app.include_router(news_router)
    return app


app = create_app(Settings())
