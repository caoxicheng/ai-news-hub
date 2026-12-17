from secrets import token_hex
from time import time
from unittest.mock import patch

import pytest
from fastapi import Response
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.config import Settings
from app.core.tokens import new_refresh_token
from app.db.session import get_session
from app.main import create_app
from app.schemas.auth import BasicUser, TokenResponse

FRONTEND = "https://www.example.test"
API = "https://api.example.test"
PATH = "/api/v1/auth/refresh"
HEADERS = {"Origin": FRONTEND, "X-CSRF-Protection": "1"}


@pytest.fixture
def client():
    app = create_app(
        Settings(
            _env_file=None,
            jwt_secret=token_hex(32),
            cors_enabled=True,
            trusted_origins=(FRONTEND,),
        )
    )

    @app.get("/api/v1/auth/test-cookie")
    async def issue_cookie(response: Response):
        app.state.refresh_cookie.set(
            response, new_refresh_token(), session_expires_at=int(time()) + 60
        )

    @app.get("/error")
    async def error():
        raise RuntimeError("private")

    with TestClient(app, base_url=API) as browser:
        yield browser


def preflight(client, origin, method="POST", headers="X-CSRF-Protection"):
    return client.options(
        PATH,
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": method,
            "Access-Control-Request-Headers": headers,
        },
    )


def test_preflight(client):
    response = preflight(
        client, FRONTEND, headers="authorization,content-type,x-csrf-protection"
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == FRONTEND
    assert response.headers["access-control-allow-credentials"] == "true"
    assert "Origin" in response.headers["vary"]
    assert preflight(client, FRONTEND, method="TRACE").status_code == 400
    assert preflight(client, FRONTEND, headers="x-other").status_code == 400


def test_login_cross_origin(client):
    path = "/api/v1/auth/login"
    client.app.dependency_overrides[get_session] = lambda: None
    preflight_response = client.options(
        path,
        headers={
            "Origin": FRONTEND,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-csrf-protection",
        },
    )
    assert preflight_response.status_code == 200
    response = client.post(path, headers=HEADERS, json={})
    assert response.status_code == 422
    assert response.headers["access-control-allow-origin"] == FRONTEND
    assert response.headers["access-control-allow-credentials"] == "true"
    assert client.post(path, headers={"Origin": FRONTEND}, json={}).status_code == 403


def test_untrusted_origin(client):
    origin = FRONTEND + ".evil.test"
    denied = preflight(client, origin)
    assert denied.status_code == 400
    assert "access-control-allow-origin" not in denied.headers
    response = client.post(PATH, headers=HEADERS | {"Origin": origin})
    assert response.status_code == 403
    assert "set-cookie" not in response.headers
    assert "access-control-allow-origin" not in response.headers


def test_credentials_and_csrf(client):
    response = client.post(PATH, headers=HEADERS)
    assert response.status_code == 400 and response.json()["code"] == 10003
    initial = client.get("/api/v1/auth/test-cookie").cookies["refresh_token"]
    data = TokenResponse(
        access_token="access",
        expires_in=60,
        user=BasicUser(id="1", username="test", nickname="test", avatar=None),
    )
    with patch(
        "app.api.auth.refresh_session",
        return_value=(data, new_refresh_token(), int(time()) + 60),
    ) as service:
        response = client.post(PATH, headers=HEADERS)
        assert service.await_args.args[1].get_secret_value() == initial
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == FRONTEND
    assert response.headers["access-control-allow-credentials"] == "true"
    assert "samesite=lax" in response.headers["set-cookie"].lower()
    assert response.cookies["refresh_token"] != initial
    denied = client.post(PATH, headers={"Origin": FRONTEND})
    assert denied.status_code == 403
    assert denied.json()["code"] == 10008
    assert denied.headers["access-control-allow-origin"] == FRONTEND
    assert "set-cookie" not in denied.headers


def test_cors_error_response(client):
    response = client.get("/error", headers=HEADERS)
    assert response.status_code == 500
    assert response.headers["access-control-allow-origin"] == FRONTEND
    assert "X-Request-ID" in response.headers["access-control-expose-headers"]
    assert "Retry-After" in response.headers["access-control-expose-headers"]
    assert "private" not in response.text


def test_cross_site_cookie_security():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, cookie_samesite="none", cookie_secure=False)
    app = create_app(
        Settings(_env_file=None, cookie_samesite="none", cookie_secure=True)
    )
    cookie = app.state.refresh_cookie
    response = Response()
    cookie.set(response, new_refresh_token(), session_expires_at=int(time()) + 60)
    cookie.clear(response)
    headers = response.headers.getlist("set-cookie")
    assert len(headers) == 2
    for header in headers:
        assert "samesite=none" in header.lower() and "Secure" in header
