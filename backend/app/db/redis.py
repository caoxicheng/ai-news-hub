from fastapi import Request
from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff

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
        # 轮换结果未知时，自动重发旧令牌会触发重放保护。
        retry=Retry(NoBackoff(), 0),
    )


async def get_redis(request: Request) -> Redis:
    return request.app.state.redis
