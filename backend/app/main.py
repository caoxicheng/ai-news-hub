from fastapi import FastAPI

from app.api.health import router as health_router
from app.core.config import Settings


def create_app(settings: Settings) -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        debug=settings.debug,
        version="0.1.0",
        description="本地开发服务。当前仅提供应用存活检查。",
    )
    app.include_router(health_router)
    return app


app = create_app(Settings())
