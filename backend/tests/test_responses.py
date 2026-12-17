import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict, StrictBool

from app.core.config import Settings
from app.core.errors import BusinessError, Error
from app.main import create_app
from app.schemas.response import Success


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    history_enabled: StrictBool


@pytest.fixture
def client():
    app = create_app(Settings(_env_file=None, mysql_password=None, debug=True))

    @app.post("/preferences", status_code=201)
    async def save(body: Preferences) -> Success[Preferences]:
        return Success[Preferences](data=body)

    @app.get("/failure/{kind}")
    async def failure(kind: str):
        if kind == "news":
            raise BusinessError(Error.NEWS_NOT_FOUND)
        if kind == "token":
            raise BusinessError(Error.TOKEN_EXPIRED)
        if kind == "limit":
            raise BusinessError(Error.RATE_LIMITED, retry_after=30)
        if kind == "auth":
            raise HTTPException(401, "private", headers={"WWW-Authenticate": "Bearer"})
        raise RuntimeError("private")

    with TestClient(app) as test_client:
        yield test_client


def test_success(client):
    response = client.post("/preferences", json={"history_enabled": False})
    assert response.status_code == 201
    assert response.json() == {
        "code": 0,
        "message": "操作成功",
        "data": {"history_enabled": False},
    }
    assert (
        response.headers["X-Request-ID"]
        != client.get("/health").headers["X-Request-ID"]
    )


def test_validation(client):
    response = client.post("/preferences", json={"history_enabled": "private"})
    assert response.status_code == 422
    assert response.json() == {
        "code": 40001,
        "message": "请求参数校验失败",
        "data": {"errors": [{"field": "history_enabled", "message": "请提供布尔值"}]},
    }
    assert response.headers["X-Request-ID"]


def test_invalid_json(client):
    response = client.post(
        "/preferences",
        content='{"private":',
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 400
    assert response.json()["code"] == 40002
    assert "private" not in response.text


@pytest.mark.parametrize(
    "path,status,code",
    [
        ("/missing", 404, 40006),
        ("/failure/news", 404, 30001),
        ("/failure/token", 401, 10002),
        ("/failure/auth", 401, 10001),
        ("/failure/limit", 429, 40004),
        ("/preferences", 405, 40003),
    ],
)
def test_errors(client, path, status, code):
    response = client.get(path)
    assert response.status_code == status
    assert response.json()["code"] == code
    assert "private" not in response.text
    assert response.headers["X-Request-ID"]
    if status == 401:
        assert response.headers["WWW-Authenticate"] == "Bearer"
    if status == 405:
        assert response.headers["Allow"] == "POST"
    if status == 429:
        assert response.headers["Retry-After"] == "30"
        assert response.json()["data"] == {"retry_after": 30}


def test_internal_error(client, caplog):
    response = client.get("/failure/unexpected")
    assert response.status_code == 500
    assert response.json() == {"code": 50000, "message": "服务内部异常", "data": None}
    assert response.headers["X-Request-ID"] in caplog.text
    assert "private" not in caplog.text
