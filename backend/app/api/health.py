import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Error
from app.core.handlers import error_response
from app.db.redis import get_redis
from app.db.session import DatabaseUnavailable, get_session
from app.schemas.health import DependencyErrorResponse, HealthResponse

router = APIRouter(tags=["系统"])


@router.get("/health", summary="检查应用是否存活")
async def health() -> HealthResponse:
    """仅检查 HTTP 服务能否响应，不连接 MySQL 或 Redis。"""
    return HealthResponse()


@router.get(
    "/health/db",
    summary="检查 MySQL 连接",
    responses={503: {"model": DependencyErrorResponse}},
)
async def database_health(
    session: Annotated[AsyncSession, Depends(get_session)],
) -> HealthResponse:
    """执行只读查询，无需业务表。"""
    try:
        async with asyncio.timeout(5):
            result = await session.scalar(text("SELECT 1"))
    except (SQLAlchemyError, OSError) as exc:
        raise DatabaseUnavailable from exc
    if result != 1:
        raise DatabaseUnavailable
    return HealthResponse(message="数据库连接正常")


@router.get(
    "/health/redis",
    summary="检查 Redis 连接",
    response_model=HealthResponse,
    responses={503: {"model": DependencyErrorResponse}},
)
async def redis_health(
    client: Annotated[Redis, Depends(get_redis)],
) -> HealthResponse | JSONResponse:
    """只执行 PING，不读取或写入业务数据。"""
    try:
        async with asyncio.timeout(3):
            if await client.ping():
                return HealthResponse(message="Redis 连接正常")
    except (RedisError, OSError):
        pass
    return error_response(Error.UNAVAILABLE, message="Redis 暂时不可用")
