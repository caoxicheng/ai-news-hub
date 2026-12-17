from http.cookies import SimpleCookie
from secrets import token_hex
from time import time
from unittest.mock import patch

import pytest
from fastapi import Request, Response
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.api.refresh_cookie import COOKIE_NAME, COOKIE_PATH, RefreshCookie
from app.core.config import Settings
from app.core.errors import BusinessError, Error
from app.core.tokens import SESSION_TTL, new_refresh_token, refresh_digest
from app.main import create_app


def test_random_refresh_credentials():
    first, second = new_refresh_token(), new_refresh_token()
    assert first != second
    assert first.get_secret_value() not in repr(first)
    assert refresh_digest(first) != refresh_digest(second)
    assert refresh_digest(first) == refresh_digest(SecretStr(first.get_secret_value()))
    assert len(refresh_digest(first)) == 64


def test_delivery_and_clear():
    app = create_app(
        Settings(
            _env_file=None,
            jwt_secret=token_hex(32),
            trusted_origins=("https://example.test",),
        )
    )
    token = new_refresh_token()
    deadline = int(time()) + 75

    @app.post("/api/v1/auth/test-issue")
    async def login(response: Response):
        access, ttl = app.state.access_tokens.issue(
            user_id=1, sid="test", auth_version=1, session_expires_at=deadline
        )
        app.state.refresh_cookie.set(response, token, session_expires_at=deadline)
        return {"access_token": access, "expires_in": ttl}

    @app.get("/api/v1/auth/probe")
    @app.get("/api/v1/test-cookie-outside-auth")
    async def probe(request: Request):
        return request.cookies.get(COOKIE_NAME) == token.get_secret_value()

    with TestClient(app, base_url="https://example.test") as client:
        client.headers.update(
            {"Origin": "https://example.test", "X-CSRF-Protection": "1"}
        )
        response = client.post("/api/v1/auth/test-issue")
        assert response.status_code == 200
        assert token.get_secret_value() not in response.text
        assert response.headers["Cache-Control"] == "no-store"
        assert 0 < response.json()["expires_in"] <= 75
        cookie = SimpleCookie(response.headers["set-cookie"])[COOKIE_NAME]
        assert cookie["httponly"] and cookie["secure"]
        assert cookie["samesite"].lower() == "lax"
        assert cookie["path"] == COOKIE_PATH and not cookie["domain"]
        assert 0 < int(cookie["max-age"]) <= 75
        assert client.get("/api/v1/auth/probe").json() is True
        assert client.get("/api/v1/test-cookie-outside-auth").json() is False
        assert client.get("http://example.test/api/v1/auth/probe").json() is False
        with patch.object(app.state.sessions, "logout") as revoke:
            cleared = client.post("/api/v1/auth/logout")
            assert client.get("/api/v1/auth/probe").json() is False
            assert client.post("/api/v1/auth/logout").status_code == 200
            revoke.assert_awaited_once_with(token)
        assert cleared.status_code == 200
        assert cleared.json() == {"code": 0, "message": "退出登录成功", "data": None}
        deleted = SimpleCookie(cleared.headers["set-cookie"])[COOKIE_NAME]
        assert deleted["path"] == COOKIE_PATH and deleted["max-age"] == "0"
        assert deleted["httponly"] and deleted["secure"]
        assert cleared.headers["Cache-Control"] == "no-store"
        assert client.get("/api/v1/auth/probe").json() is False


def test_max_lifetime_and_expiry():
    response = Response()
    cookie = RefreshCookie()
    now = int(time())
    cookie.set(response, new_refresh_token(), session_expires_at=now + SESSION_TTL * 2)
    assert "Max-Age=604800" in response.headers["set-cookie"]
    with pytest.raises(BusinessError) as exc:
        cookie.set(Response(), new_refresh_token(), session_expires_at=now)
    assert exc.value.error is Error.INVALID_REFRESH
