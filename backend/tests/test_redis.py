import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError

from app.core.config import Settings
from app.core.errors import BusinessError, Error
from app.core.tokens import new_refresh_token
from app.main import create_app
from app.services.sessions import SessionStore


def test_redis_outage_is_not_a_login_failure():
    redis = AsyncMock()
    redis.mget.side_effect = ConnectionError("private")
    with pytest.raises(BusinessError) as exc:
        asyncio.run(SessionStore(redis).for_refresh(new_refresh_token()))
    assert exc.value.error is Error.UNAVAILABLE
    redis.mget.assert_awaited_once()


def test_shared_client_without_mysql():
    app = create_app(Settings(_env_file=None, mysql_password=None))
    redis = AsyncMock()
    redis.ping.return_value = True
    with patch("app.main.build_redis", return_value=redis) as build:
        with TestClient(app) as client:
            for _ in range(2):
                response = client.get("/health/redis")
                assert response.status_code == 200
                assert response.json()["code"] == 0
            build.assert_called_once()
            assert redis.ping.await_count == 2
            redis.aclose.assert_not_awaited()
        redis.aclose.assert_awaited_once()


@pytest.mark.parametrize("failure", [ConnectionError("private"), TimeoutError()])
def test_redis_unavailable(failure):
    app = create_app(Settings(_env_file=None, mysql_password=None))
    redis = AsyncMock()
    redis.ping.side_effect = failure
    with patch("app.main.build_redis", return_value=redis), TestClient(app) as client:
        response = client.get("/health/redis")
        assert response.status_code == 503
        assert response.json() == {
            "code": 50001,
            "message": "Redis 暂时不可用",
            "data": None,
        }
        assert client.get("/health").status_code == 200
        redis.ping.assert_awaited_once()
