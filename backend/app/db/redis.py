from fastapi import Request
from redis.asyncio import Redis

from app.core.config import Settings


def build_redis(settings: Settings) -> Redis:
    """客户端自带连接池，首次执行命令时建立连接。"""
    return Redis(
        host=settings.redis_host,
        port=settings.redis_port,
        decode_responses=True,
        socket_connect_timeout=2,
        socket_timeout=2,
        max_connections=20,
    )


async def get_redis(request: Request) -> Redis:
    return request.app.state.redis
