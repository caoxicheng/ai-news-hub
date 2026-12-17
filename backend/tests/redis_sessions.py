"""显式运行的真实 Redis 集成测试，仅在临时容器中写入。"""

import asyncio
import subprocess
from secrets import token_hex

import pytest
from pydantic import SecretStr
from redis.exceptions import ConnectionError

from app.core.config import Settings
from app.core.errors import BusinessError, Error
from app.core.tokens import SESSION_TTL, AccessTokens, refresh_digest
from app.db.redis import build_redis
from app.services.sessions import SessionStore


@pytest.fixture(scope="module")
def port():
    container = subprocess.check_output(
        [
            "docker",
            "run",
            "--rm",
            "-d",
            "--tmpfs",
            "/data",
            "-p",
            "127.0.0.1::6379",
            "redis:7-alpine",
        ],
        text=True,
    ).strip()
    try:
        address = subprocess.check_output(
            ["docker", "port", container, "6379/tcp"], text=True
        )
        yield int(address.strip().split(":")[-1])
    finally:
        subprocess.run(["docker", "stop", container], check=True)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def store(port, anyio_backend):
    settings = Settings(_env_file=None, redis_host="127.0.0.1", redis_port=port)
    async with build_redis(settings) as client:
        for _ in range(40):
            try:
                await client.ping()
                break
            except ConnectionError:
                await asyncio.sleep(0.1)
        yield SessionStore(client)


pytestmark = pytest.mark.anyio


async def test_devices_and_logout(store):
    phone, token = await store.create(101, 1)
    laptop, other = await store.create(101, 1)
    assert phone.sid != laptop.sid
    devices = "auth:user_sessions:101"
    assert await store.redis.smembers(devices) == {phone.sid, laptop.sid}
    assert 0 < await store.redis.ttl(devices) <= SESSION_TTL
    jwt = AccessTokens(SecretStr(token_hex(32)))
    access, _ = jwt.issue(
        user_id=101, sid=phone.sid, auth_version=1, session_expires_at=phone.expires_at
    )
    claims = jwt.verify(access)
    assert await store.validate_access(claims) == phone
    for invalid in ({"auth_version": 2}, {"sub": "102"}):
        with pytest.raises(BusinessError):
            await store.validate_access(claims.model_copy(update=invalid))
    await store.logout(token)
    await store.logout(token)
    with pytest.raises(BusinessError) as exc:
        await store.validate_access(claims)
    assert exc.value.error is Error.SESSION_EXPIRED
    assert await store.for_refresh(other) == laptop
    assert await store.redis.smembers(devices) == {laptop.sid}


async def test_rotation_and_replay(store):
    session, token = await store.create(102, 1)
    raw = await store.redis.hgetall(f"auth:session:{session.sid}")
    assert token.get_secret_value() not in str(raw)
    assert raw["digest"] == refresh_digest(token)
    new = await store.rotate(await store.for_refresh(token), token)
    rotated = await store.for_refresh(new)
    assert rotated.expires_at == session.expires_at
    assert rotated.digest != session.digest
    assert not await store.redis.exists(f"auth:refresh:{session.digest}")
    for key in (
        f"auth:session:{session.sid}",
        f"auth:used_refresh:{session.digest}",
        f"auth:refresh:{rotated.digest}",
    ):
        assert await store.redis.expiretime(key) == session.expires_at
    for credential in (token, new):
        with pytest.raises(BusinessError) as exc:
            await store.for_refresh(credential)
        assert exc.value.error is Error.INVALID_REFRESH


async def test_concurrent_rotation(store):
    session, token = await store.create(103, 1)
    results = await asyncio.gather(
        store.rotate(session, token),
        store.rotate(session, token),
        return_exceptions=True,
    )
    assert sum(isinstance(result, SecretStr) for result in results) == 1
    failure = next(result for result in results if isinstance(result, BusinessError))
    assert failure.error is Error.INVALID_REFRESH
    assert not await store.redis.exists(f"auth:session:{session.sid}")


async def test_password_change(store):
    old, token = await store.create(104, 1)
    fresh, new = await store.create(104, 2)
    await store.revoke_older_versions(104, 2)
    assert not await store.redis.exists(f"auth:session:{old.sid}")
    with pytest.raises(BusinessError):
        await store.for_refresh(token)
    assert await store.for_refresh(new) == fresh


async def test_expired_session(store, monkeypatch):
    monkeypatch.setattr("app.services.sessions.SESSION_TTL", 2)
    session, token = await store.create(105, 1)
    await asyncio.sleep(2.1)
    assert not await store.redis.exists(
        f"auth:session:{session.sid}",
        f"auth:refresh:{session.digest}",
        "auth:user_sessions:105",
    )
    with pytest.raises(BusinessError) as exc:
        await store.for_refresh(token)
    assert exc.value.error is Error.INVALID_REFRESH
