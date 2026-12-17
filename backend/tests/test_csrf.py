import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.config import Settings
from app.db.session import get_session
from app.main import create_app

ORIGIN = "https://news.example.test"
HEADERS = {"Origin": ORIGIN, "X-CSRF-Protection": "1"}


@pytest.fixture
def client():
    app = create_app(Settings(_env_file=None, trusted_origins=(ORIGIN,)))

    app.dependency_overrides[get_session] = lambda: None

    @app.put("/api/v1/users/me/password")
    async def write_cookie():
        return {"ok": True}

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
    expected = {"login": 422, "refresh": 400}.get(path.split("/")[-1], 200)
    assert allowed.status_code == expected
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
