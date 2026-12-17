from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError

from app.core.config import Settings
from app.db.session import get_session
from app.main import create_app
from app.schemas.auth import RegisterRequest

PATH = "/api/v1/auth/register"
PASSWORD = "  今天在本地测试注册 2026-12  "


@pytest.fixture
def client():
    app = create_app(Settings(_env_file=None, mysql_password=None))
    app.dependency_overrides[get_session] = lambda: None
    with TestClient(app) as browser:
        app.state.redis = AsyncMock()
        app.state.redis.eval.return_value = 0
        yield browser


@pytest.mark.parametrize(
    "payload,field",
    [
        ({"username": "abc", "password": PASSWORD}, "username"),
        ({"username": "测试账号", "password": PASSWORD}, "username"),
        ({"username": "user.name", "password": PASSWORD}, "username"),
        ({"username": "a" * 21, "password": PASSWORD}, "username"),
        ({"username": "user"}, "password"),
        ({"username": "user", "password": "短密码"}, "password"),
        ({"username": "user", "password": PASSWORD * 8}, "password"),
        ({"username": "user", "password": " " * 16}, "password"),
        ({"username": "user", "password": "123456789012345"}, "password"),
        ({"username": "user", "password": "Password123456789"}, "password"),
        ({"username": "user", "password": PASSWORD, "status": 1}, "status"),
    ],
)
def test_reject_invalid_registration(client, payload, field):
    response = client.post(PATH, json=payload)
    assert response.status_code == 422
    assert response.json()["code"] == 40001
    assert response.json()["data"]["errors"][0]["field"] == field
    assert PASSWORD not in response.text


def test_normalization_and_length_boundaries():
    for size in (15, 128):
        password = "中" + "a" * (size - 2) + " "
        body = RegisterRequest(username="Ab_1", password=password)
        assert body.username == "ab_1"
        assert body.password.get_secret_value() == password
        assert password not in repr(body)


def test_redis_failure(client):
    client.app.state.redis.eval.side_effect = ConnectionError("private")
    response = client.post(PATH, json={"username": "user", "password": PASSWORD})
    assert response.status_code == 503
    assert response.json()["code"] == 50001
    assert "private" not in response.text
