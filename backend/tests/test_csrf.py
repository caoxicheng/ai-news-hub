import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.config import Settings
from app.main import create_app

ORIGIN = "https://news.example.test"
HEADERS = {"Origin": ORIGIN, "X-CSRF-Protection": "1"}


@pytest.fixture
def client():
    app = create_app(Settings(_env_file=None, trusted_origins=(ORIGIN,)))
    router = APIRouter(prefix="/auth")

    @router.post("/login")
    @router.post("/refresh")
    @router.post("/logout")
    @app.put("/api/v1/users/me/password")
    async def write_cookie():
        return {"ok": True}

    @router.post("/register")
    async def register():
        return {"ok": True}

    app.include_router(router, prefix="/api/v1")
    with TestClient(app, base_url=ORIGIN) as browser:
        yield browser


@pytest.mark.parametrize(
    "method,path",
    [
        ("POST", "/api/v1/auth/login"),
        ("POST", "/api/v1/auth/refresh"),
        ("POST", "/api/v1/auth/logout"),
        ("PUT", "/api/v1/users/me/password"),
    ],
)
def test_cookie_writes(client, method, path):
    denied = client.request(method, path)
    assert denied.status_code == 403
    assert denied.json()["code"] == 10008
    assert denied.headers["Cache-Control"] == "no-store"
    assert denied.headers["X-Request-ID"]
    allowed = client.request(method, path + "?source=h5", headers=HEADERS)
    assert allowed.status_code == 200
    assert allowed.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": ORIGIN},
        {"X-CSRF-Protection": "1"},
        HEADERS | {"Origin": "null"},
        HEADERS | {"Origin": "http://news.example.test"},
        HEADERS | {"Origin": "https://news.example.test:8443"},
        HEADERS | {"Origin": "https://news.example.test.evil.test"},
        HEADERS | {"Origin": "https://other.example.test"},
        HEADERS | {"Origin": "http://localhost:5173"},
        HEADERS | {"X-CSRF-Protection": "0"},
        [*HEADERS.items(), ("Origin", ORIGIN)],
        [*HEADERS.items(), ("X-CSRF-Protection", "1")],
    ],
)
def test_reject_untrusted_requests(client, headers):
    response = client.post("/api/v1/auth/refresh", headers=headers)
    assert response.status_code == 403
    assert response.json()["code"] == 10008
    assert "set-cookie" not in response.headers


def test_other_routes_and_preflight(client):
    assert client.get("/health").status_code == 200
    assert client.post("/api/v1/auth/register").status_code == 200
    response = client.options(
        "/api/v1/auth/login",
        headers={
            "Origin": "https://other.example.test",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "X-CSRF-Protection",
        },
    )
    assert "access-control-allow-origin" not in response.headers


@pytest.mark.parametrize(
    "origin", ["*", "null", ORIGIN + "/", ORIGIN + "/login", "https://*.test"]
)
def test_invalid_origin_configuration(origin):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, trusted_origins=(origin,))
