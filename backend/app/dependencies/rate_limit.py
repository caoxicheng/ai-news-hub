from fastapi import Request

from app.core.errors import BusinessError, Error
from app.services.sessions import redis_errors

# 固定窗口。计数和过期在同一脚本完成，避免产生永久计数器。
_RATE_LIMIT = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('EXPIRE', KEYS[1], 60) end
if count > tonumber(ARGV[1]) then return math.max(1, redis.call('TTL', KEYS[1])) end
return 0
"""


async def check_limit(request: Request, key: str, limit: int) -> None:
    with redis_errors():
        seconds = await request.app.state.redis.eval(_RATE_LIMIT, 1, key, limit)
    if seconds:
        raise BusinessError(Error.RATE_LIMITED, retry_after=seconds)
