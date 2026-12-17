from secrets import token_hex
from time import time
from types import SimpleNamespace
from typing import Annotated
from unittest.mock import AsyncMock, Mock

import jwt
import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.session import get_optional_session, get_session
from app.dependencies.auth import AuthenticatedUser, get_current_user, get_optional_user
from app.main import create_app


@pytest.fixture
def auth():
    secret = token_hex(32)
    app = create_app(Settings(_env_file=None, mysql_password=None, jwt_secret=secret))
    db = AsyncMock(spec=AsyncSession)
    row = SimpleNamespace(id=101, status=1, auth_version=2)
    db.execute.return_value = Mock()
    db.execute.return_value.one_or_none.return_value = row
    app.dependency_overrides[get_optional_session] = lambda: db

    @app.get("/optional")
    async def optional(
        user: Annotated[AuthenticatedUser | None, Depends(get_optional_user)],
    ):
        return str(user.id) if user else None

    @app.get("/required")
    async def required(user: Annotated[AuthenticatedUser, Depends(get_current_user)]):
        return str(user.id)

    @app.get("/shared")
    async def shared(
        user: Annotated[AuthenticatedUser, Depends(get_current_user)],
        session: Annotated[AsyncSession, Depends(get_session)],
    ):
        return session is db and user.id == 101

    now = int(time())
    token, _ = app.state.access_tokens.issue(
        user_id=101, sid="phone", auth_version=2, session_expires_at=now + 3600
    )
    with TestClient(app) as client:
        redis = AsyncMock()
        redis.hgetall.return_value = {
            "user_id": "101",
            "auth_version": "2",
            "created_at": str(now),
            "expires_at": str(now + 3600),
            "digest": "test",
        }
        app.state.sessions.redis = redis
        yield SimpleNamespace(
            client=client,
            db=db,
            redis=redis,
            row=row,
            secret=secret,
            headers={"Authorization": f"Bearer {token}"},
        )


def assert_error(response, status, code):
    assert response.status_code == status
    assert response.json()["code"] == code
    if status == 401:
        assert response.headers["WWW-Authenticate"] == "Bearer"


def test_guest(auth):
    response = auth.client.get("/optional")
    assert response.status_code == 200 and response.json() is None
    assert_error(auth.client.get("/required"), 401, 10001)
    auth.redis.hgetall.assert_not_awaited()
    auth.db.execute.assert_not_awaited()


@pytest.mark.parametrize("value", ["", "Bearer", "Basic abc", "Bearer broken"])
def test_bad_credentials_are_not_guests(auth, value):
    for path in ("/optional", "/required"):
        response = auth.client.get(path, headers={"Authorization": value})
        assert_error(response, 401, 10004)
    auth.redis.hgetall.assert_not_awaited()


def test_duplicate_credentials(auth):
    headers = list(auth.headers.items()) * 2
    assert_error(auth.client.get("/optional", headers=headers), 401, 10004)


def test_expired_token(auth):
    now = int(time())
    claims = {
        "iss": "ai-news-hub",
        "aud": "ai-news-api",
        "sub": "101",
        "sid": "phone",
        "type": "access",
        "auth_version": 2,
        "iat": now - 60,
        "exp": now - 1,
    }
    expired = jwt.encode(claims, auth.secret, algorithm="HS256")
    headers = {"Authorization": f"Bearer {expired}"}
    assert_error(auth.client.get("/optional", headers=headers), 401, 10002)
    assert_error(auth.client.get("/api/v1/users/me", headers=headers), 401, 10002)
    auth.redis.hgetall.assert_not_awaited()


def test_authenticated(auth):
    for path in ("/required", "/optional"):
        response = auth.client.get(path, headers=auth.headers)
        assert response.status_code == 200 and response.json() == "101"
    assert auth.client.get("/shared", headers=auth.headers).json() is True
    auth.redis.hgetall.assert_awaited_with("auth:session:phone")
    assert "password_hash" not in str(auth.db.execute.await_args.args[0])
    auth.db.commit.assert_not_awaited()


def test_revoked_session(auth):
    auth.redis.hgetall.return_value = {}
    assert_error(auth.client.get("/optional", headers=auth.headers), 401, 10007)
    auth.db.execute.assert_not_awaited()


def test_disabled_user(auth):
    auth.row.status = 0
    assert_error(auth.client.get("/api/v1/users/me", headers=auth.headers), 403, 10005)
    assert_error(auth.client.get("/required", headers=auth.headers), 403, 10005)


def test_changed_version_and_missing_account(auth):
    auth.row.auth_version += 1
    assert_error(auth.client.get("/required", headers=auth.headers), 401, 10007)
    auth.db.execute.return_value.one_or_none.return_value = None
    assert_error(auth.client.get("/required", headers=auth.headers), 401, 10007)


def test_unavailable_services(auth):
    auth.redis.hgetall.side_effect = ConnectionError("private")
    assert_error(auth.client.get("/optional", headers=auth.headers), 503, 50001)
    auth.db.execute.assert_not_awaited()
    auth.redis.hgetall.side_effect = None
    auth.db.execute.side_effect = OperationalError("SELECT", {}, Exception("private"))
    assert_error(auth.client.get("/required", headers=auth.headers), 503, 50001)


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"nickname": None},
        {"nickname": ""},
        {"nickname": " \t　"},
        {"nickname": "中" * 31},
        {"nickname": 123},
        {"nickname": "测试", "status": 0},
        {"nickname": "测试", "id": "2"},
        {"nickname": "测试", "auth_version": 1},
        {"nickname": "测试", "username": "other"},
    ],
)
def test_profile_rejects_invalid_fields(auth, payload):
    response = auth.client.patch("/api/v1/users/me", headers=auth.headers, json=payload)
    assert_error(response, 422, 40001)
    assert auth.db.execute.await_count == 1
    auth.db.commit.assert_not_awaited()


def test_profile_requires_login(auth):
    result = auth.client.patch("/api/v1/users/me", json={"nickname": "读者"})
    assert_error(result, 401, 10001)
    auth.db.execute.assert_not_awaited()


def test_profile_rechecks_identity(auth):
    auth.db.execute.return_value.rowcount = 0
    result = auth.client.patch(
        "/api/v1/users/me", headers=auth.headers, json={"nickname": "读者"}
    )
    assert_error(result, 401, 10007)
    auth.db.commit.assert_not_awaited()
