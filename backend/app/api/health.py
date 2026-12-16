from fastapi import APIRouter

from app.schemas.health import HealthResponse

router = APIRouter(tags=["系统"])


@router.get("/health", summary="检查应用是否存活")
async def health() -> HealthResponse:
    """仅检查 HTTP 服务能否响应，不连接 MySQL 或 Redis。"""
    return HealthResponse()
