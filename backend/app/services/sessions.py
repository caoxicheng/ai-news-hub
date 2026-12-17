"""Redis 登录会话。账号状态及 MySQL 认证版本由调用方核对。"""

from contextlib import contextmanager
from dataclasses import dataclass, field
from secrets import token_urlsafe
from time import time

from pydantic import SecretStr
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.errors import BusinessError, Error
from app.core.tokens import SESSION_TTL, AccessClaims, new_refresh_token, refresh_digest


@dataclass(frozen=True)
class Session:
    sid: str
    user_id: int
    auth_version: int
    created_at: int
    expires_at: int
    digest: str = field(repr=False)


@contextmanager
def redis_errors():
    try:
        yield
    except (RedisError, OSError) as exc:
        raise BusinessError(Error.UNAVAILABLE) from exc


# 必须同时匹配会话和当前索引。整个脚本执行期间其他请求无法插入。
_ROTATE = """
local deadline = redis.call('HGET', KEYS[1], 'expires_at')
if not deadline or tonumber(deadline) <= tonumber(redis.call('TIME')[1]) then
    return 0
end
if redis.call('HGET', KEYS[1], 'digest') ~= ARGV[2]
    or redis.call('GET', KEYS[2]) ~= ARGV[1] then
    return 0
end
redis.call('SET', KEYS[3], ARGV[1], 'EXAT', deadline)
redis.call('SET', KEYS[4], ARGV[1], 'EXAT', deadline)
redis.call('HSET', KEYS[1], 'digest', ARGV[3])
redis.call('DEL', KEYS[2])
return 1
"""

# 退出与轮换并发时，若摘要已变化，调用方重新读取后再撤销。
_REVOKE = """
local digest = redis.call('HGET', KEYS[1], 'digest')
if digest and digest ~= ARGV[2] then return 0 end
redis.call('DEL', KEYS[1], KEYS[2])
redis.call('SREM', KEYS[3], ARGV[1])
return 1
"""


class SessionStore:
    def __init__(self, redis: Redis):
        self.redis = redis

    async def create(
        self, user_id: int, auth_version: int
    ) -> tuple[Session, SecretStr]:
        now = int(time())
        deadline = now + SESSION_TTL
        sid = token_urlsafe(32)
        token = new_refresh_token()
        digest = refresh_digest(token)
        key = f"auth:session:{sid}"
        devices = f"auth:user_sessions:{user_id}"
        with redis_errors():
            pipe = self.redis.pipeline(transaction=True)
            pipe.hset(
                key,
                mapping={
                    "user_id": user_id,
                    "auth_version": auth_version,
                    "created_at": now,
                    "expires_at": deadline,
                    "digest": digest,
                },
            )
            pipe.expireat(key, deadline)
            pipe.set(f"auth:refresh:{digest}", sid, exat=deadline)
            pipe.sadd(devices, sid)
            pipe.expireat(devices, deadline, nx=True)
            pipe.expireat(devices, deadline, gt=True)
            await pipe.execute()
        return Session(sid, user_id, auth_version, now, deadline, digest), token

    async def _get(self, sid: str) -> Session | None:
        with redis_errors():
            row = await self.redis.hgetall(f"auth:session:{sid}")
        if not row or int(row["expires_at"]) <= int(time()):
            return None
        return Session(
            sid,
            int(row["user_id"]),
            int(row["auth_version"]),
            int(row["created_at"]),
            int(row["expires_at"]),
            row["digest"],
        )

    async def validate_access(self, claims: AccessClaims) -> Session:
        session = await self._get(claims.sid)
        if (
            session is None
            or str(session.user_id) != claims.sub
            or session.auth_version != claims.auth_version
            or claims.exp > session.expires_at
        ):
            raise BusinessError(Error.SESSION_EXPIRED)
        return session

    async def _lookup(self, digest: str) -> tuple[str | None, str | None]:
        with redis_errors():
            current, used = await self.redis.mget(
                f"auth:refresh:{digest}", f"auth:used_refresh:{digest}"
            )
        return current, used

    async def for_refresh(self, token: SecretStr) -> Session:
        """先定位会话，供调用方在轮换前核对 MySQL 账号和认证版本。"""
        digest = refresh_digest(token)
        sid, used_sid = await self._lookup(digest)
        if used_sid:
            await self.revoke(used_sid)
            raise BusinessError(Error.INVALID_REFRESH)
        session = await self._get(sid) if sid else None
        if session is None:
            raise BusinessError(Error.INVALID_REFRESH)
        if session.digest != digest:
            await self.revoke(sid)
            raise BusinessError(Error.INVALID_REFRESH)
        return session

    async def rotate(self, session: Session, current_token: SecretStr) -> SecretStr:
        """只接受 for_refresh 校验过的快照，不延长首次登录的截止时间。"""
        if refresh_digest(current_token) != session.digest:
            raise BusinessError(Error.INVALID_REFRESH)
        token = new_refresh_token()
        digest = refresh_digest(token)
        with redis_errors():
            rotated = await self.redis.eval(
                _ROTATE,
                4,
                f"auth:session:{session.sid}",
                f"auth:refresh:{session.digest}",
                f"auth:used_refresh:{session.digest}",
                f"auth:refresh:{digest}",
                session.sid,
                session.digest,
                digest,
            )
        if not rotated:
            await self.revoke(session.sid)
            raise BusinessError(Error.INVALID_REFRESH)
        return token

    async def revoke(self, sid: str) -> None:
        for _ in range(3):
            session = await self._get(sid)
            if not session:
                return
            with redis_errors():
                removed = await self.redis.eval(
                    _REVOKE,
                    3,
                    f"auth:session:{sid}",
                    f"auth:refresh:{session.digest}",
                    f"auth:user_sessions:{session.user_id}",
                    sid,
                    session.digest,
                )
            if removed:
                return
        raise BusinessError(Error.UNAVAILABLE)

    async def logout(self, token: SecretStr) -> None:
        current, used = await self._lookup(refresh_digest(token))
        if sid := current or used:
            await self.revoke(sid)

    async def revoke_older_versions(self, user_id: int, auth_version: int) -> None:
        """改密后只清理旧版本，保留刚刚重新登录的设备。"""
        devices = f"auth:user_sessions:{user_id}"
        with redis_errors():
            async for sid in self.redis.sscan_iter(devices):
                session = await self._get(sid)
                if session is None or session.user_id != user_id:
                    await self.redis.srem(devices, sid)
                elif session.auth_version < auth_version:
                    await self.revoke(sid)
