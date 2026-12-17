from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError

from app.core.config import Settings
from app.main import create_app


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
