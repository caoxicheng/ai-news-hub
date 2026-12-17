"""显式运行，在两个临时容器中验证注册和登录。"""

import asyncio
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from secrets import token_hex
from time import sleep
from typing import Annotated
from unittest.mock import patch

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from pydantic import SecretStr
from redis.exceptions import ConnectionError

from app.core.config import Settings
from app.core.passwords import verify_password
from app.dependencies.auth import AuthenticatedUser, get_current_user
from app.main import create_app
from app.models import Notification, UserSettings

LOGIN = "/api/v1/auth/login"
ORIGIN = "https://news.example.test"
HEADERS = {"Origin": ORIGIN, "X-CSRF-Protection": "1"}
PATH = "/api/v1/auth/register"
PASSWORD = "  今天在本地测试注册 2026-12  "


@contextmanager
def temporary_service(image, port, data, variables):
    cmd = ["docker", "run", "--rm", "-d", "--tmpfs", data, "-p", f"127.0.0.1::{port}"]
    for name in variables:
        cmd.extend(["-e", name])
    container = subprocess.check_output(
        [*cmd, image], env=os.environ | variables, text=True
    ).strip()
    try:
        address = subprocess.check_output(
            ["docker", "port", container, f"{port}/tcp"], text=True
        )
        yield container, int(address.strip().split(":")[-1])
    finally:
        subprocess.run(["docker", "stop", container], check=True)


def query(container, sql):
    return subprocess.check_output(
        [
            "docker",
            "exec",
            "-i",
            container,
            "sh",
            "-ec",
            'MYSQL_PWD="$MYSQL_PASSWORD" mysql -h 127.0.0.1 -u "$MYSQL_USER" -BN "$MYSQL_DATABASE"',
        ],
        input=sql,
        text=True,
        stderr=subprocess.PIPE,
    ).strip()


@pytest.fixture(scope="module")
def services():
    password = token_hex(32)
    env = {
        "MYSQL_DATABASE": "registration_test",
        "MYSQL_USER": "test_user",
        "MYSQL_PASSWORD": password,
        "MYSQL_ROOT_PASSWORD": token_hex(32),
    }
    with (
        temporary_service("mysql:8.4", 3306, "/var/lib/mysql", env) as (mysql, port),
        temporary_service("redis:7-alpine", 6379, "/data", {}) as (_, redis_port),
    ):
        for _ in range(90):
            try:
                if query(mysql, "SELECT 1") == "1":
                    break
            except subprocess.CalledProcessError:
                sleep(0.5)
        else:
            pytest.fail("临时 MySQL 启动超时")
        config = {
            "mysql_host": "127.0.0.1",
            "mysql_port": port,
            "mysql_user": env["MYSQL_USER"],
            "mysql_database": env["MYSQL_DATABASE"],
            "mysql_password": password,
            "redis_host": "127.0.0.1",
            "redis_port": redis_port,
            "register_limit": 100,
        }
        subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            check=True,
            env=os.environ
            | {f"AI_NEWS_{k.upper()}": str(v) for k, v in config.items()},
        )
        app = create_app(
            Settings(
                _env_file=None,
                jwt_secret=token_hex(32),
                trusted_origins=(ORIGIN,),
                **config,
            )
        )

        @app.get("/private")
        async def private(
            user: Annotated[AuthenticatedUser, Depends(get_current_user)],
        ):
            return user.id

        with TestClient(app, base_url=ORIGIN) as client:
            yield client, mysql


def test_registration(services):
    client, mysql = services
    payload = {"username": "New_User", "password": PASSWORD}
    response = client.post(PATH, json=payload)
    assert response.status_code == 201, response.text
    assert "set-cookie" not in response.headers
    assert response.headers["cache-control"] == "no-store"
    data = response.json()["data"]
    assert set(data) == {"id", "username", "nickname", "avatar", "created_at"}
    assert data["username"] == data["nickname"] == "new_user"
    assert data["id"].isdigit() and data["created_at"].endswith("Z")
    assert data["avatar"] is None
    row = query(
        mysql,
        """
        SELECT u.password_hash, s.notification_enabled, s.history_enabled, n.type,
               n.read_at IS NULL FROM users u JOIN user_settings s ON s.user_id=u.id
        JOIN notifications n ON n.user_id=u.id WHERE u.username='new_user'
    """,
    ).split("\t")
    assert row[1:] == ["1", "1", "1", "1"]
    assert row[0].startswith("$argon2id$") and asyncio.run(
        verify_password(PASSWORD, row[0])
    )
    duplicate = client.post(PATH, json=payload | {"username": "new_user"})
    assert duplicate.status_code == 409 and duplicate.json()["code"] == 20001


def test_concurrent_registration(services):
    client, mysql = services

    def register(name):
        return client.post(
            PATH, json={"username": name, "password": PASSWORD}
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(register, ["RaceUser", "raceuser"])) == [201, 409]
    assert (
        query(
            mysql,
            """
        SELECT COUNT(*) FROM users u JOIN user_settings s ON s.user_id=u.id
        JOIN notifications n ON n.user_id=u.id WHERE u.username='raceuser'
    """,
        )
        == "1"
    )


@pytest.mark.parametrize("target", ["add_default_settings", "add_welcome_message"])
def test_rollback(services, target):
    client, mysql = services

    def fail(session, user_id):
        if target == "add_default_settings":
            session.add(UserSettings(user_id=user_id, history_enabled=9))
        else:
            session.add(
                Notification(user_id=user_id, type=9, title="测试", content="测试")
            )

    counts = "SELECT (SELECT COUNT(*) FROM users), (SELECT COUNT(*) FROM user_settings), (SELECT COUNT(*) FROM notifications)"
    before = query(mysql, counts)
    with patch(f"app.repositories.users.{target}", fail):
        response = client.post(
            PATH, json={"username": "rollback", "password": PASSWORD}
        )
    assert response.status_code == 500
    assert response.json()["code"] == 50000
    assert query(mysql, counts) == before


def test_rate_limit(services):
    client, _ = services
    assert client.post(PATH, json={}).status_code == 422
    with patch.object(client.app.state, "register_limit", 1):
        response = client.post(PATH, json={})
    assert response.status_code == 429
    assert response.json()["code"] == 40004
    seconds = response.json()["data"]["retry_after"]
    assert 0 < seconds <= 60
    assert int(response.headers["retry-after"]) == seconds


def login(client, username, password=PASSWORD):
    return client.post(
        LOGIN, headers=HEADERS, json={"username": username, "password": password}
    )


def test_login(services):
    client, mysql = services
    payload = {"username": "Login_01", "password": PASSWORD}
    uid = client.post(PATH, json=payload).json()["data"]["id"]
    response = login(client, "LOGIN_01")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    data = response.json()["data"]
    assert set(data) == {"user", "access_token", "expires_in", "token_type"}
    assert data["user"] == {
        "id": uid,
        "username": "login_01",
        "nickname": "login_01",
        "avatar": None,
    }
    assert data["token_type"] == "Bearer" and 0 < data["expires_in"] <= 1800
    cookie = response.headers["set-cookie"]
    assert all(
        attr in cookie
        for attr in ("HttpOnly", "Secure", "Path=/api/v1/auth", "SameSite=lax")
    )
    token = response.cookies["refresh_token"]
    assert token not in response.text
    state = client.app.state
    claims = state.access_tokens.verify(data["access_token"])
    session = client.portal.call(state.sessions.for_refresh, SecretStr(token))
    assert session.sid == claims.sid and claims.sub == uid
    headers = {"Authorization": "Bearer " + data["access_token"]}
    assert client.get("/private", headers=headers).json() == int(uid)
    assert (
        query(
            mysql,
            "SELECT last_login_at IS NOT NULL FROM users WHERE username='login_01'",
        )
        == "1"
    )
    second = login(client, "Login_01")
    assert (
        state.access_tokens.verify(second.json()["data"]["access_token"]).sid
        != claims.sid
    )


def test_login_rejected(services):
    client, mysql = services
    assert (
        client.post(PATH, json={"username": "denied", "password": PASSWORD}).status_code
        == 201
    )
    responses = [
        login(client, "missing"),
        login(client, "denied", PASSWORD.strip()),
        login(client, "denied", "bad"),
    ]
    query(mysql, "UPDATE users SET status=0 WHERE username='denied'")
    responses.append(login(client, "denied"))
    for response in responses:
        assert response.status_code == 400 and response.json()["code"] == 10006
        assert response.json()["message"] == "用户名或密码错误"
        assert "set-cookie" not in response.headers
    assert (
        query(mysql, "SELECT last_login_at IS NULL FROM users WHERE username='denied'")
        == "1"
    )


def test_login_compensation(services):
    client, mysql = services
    uid = client.post(PATH, json={"username": "changed", "password": PASSWORD}).json()[
        "data"
    ]["id"]
    state = client.app.state
    with patch("app.repositories.users.record_login", side_effect=OSError):
        response = login(client, "changed")
    assert response.status_code == 503 and "set-cookie" not in response.headers
    assert not client.portal.call(state.redis.exists, f"auth:user_sessions:{uid}")
    assert (
        query(mysql, "SELECT last_login_at IS NULL FROM users WHERE username='changed'")
        == "1"
    )


def test_login_limits_and_redis_outage(services):
    client, _ = services
    state = client.app.state
    with patch.object(state.redis, "eval", side_effect=ConnectionError):
        response = login(client, "limited")
    assert response.status_code == 503 and response.json()["code"] == 50001
    assert login(client, "limited").status_code == 400
    with patch.object(state, "login_account_limit", 1):
        account = login(client, "LIMITED")
    with patch.object(state, "login_ip_limit", 1):
        ip = login(client, "another")
    for response in (account, ip):
        assert response.status_code == 429 and response.json()["code"] == 40004
        assert 0 < int(response.headers["retry-after"]) <= 60


REFRESH = "/api/v1/auth/refresh"


def start_session(client, username):
    payload = {"username": username, "password": PASSWORD}
    assert client.post(PATH, json=payload).status_code == 201
    return login(client, username).cookies["refresh_token"]


def test_refresh_rotation_and_replay(services):
    client, _ = services
    old = start_session(client, "rotate_me")
    state = client.app.state
    original = client.portal.call(state.sessions.for_refresh, SecretStr(old))
    response = client.post(
        REFRESH, headers=HEADERS | {"Authorization": "Bearer expired"}
    )
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    new = response.cookies["refresh_token"]
    assert new != old and old not in response.text and new not in response.text
    assert "HttpOnly" in response.headers["set-cookie"]
    rotated = client.portal.call(state.sessions.for_refresh, SecretStr(new))
    assert (rotated.sid, rotated.expires_at) == (original.sid, original.expires_at)
    data = response.json()["data"]
    assert data["user"]["username"] == "rotate_me"
    assert state.access_tokens.verify(data["access_token"]).sid == original.sid
    headers = {"Authorization": "Bearer " + data["access_token"]}
    assert client.get("/private", headers=headers).status_code == 200
    replay = client.post(REFRESH, headers=HEADERS | {"Cookie": f"refresh_token={old}"})
    assert replay.status_code == 400 and replay.json()["code"] == 10003
    assert client.get("/private", headers=headers).status_code == 401
    assert client.post(REFRESH, headers=HEADERS).json()["code"] == 10003


@pytest.mark.parametrize(
    "username,change,code",
    [("changed_pwd", "auth_version=2", 10003), ("disabled_now", "status=0", 10005)],
)
def test_refresh_rechecks_account(services, username, change, code):
    client, mysql = services
    start_session(client, username)
    query(mysql, f"UPDATE users SET {change} WHERE username='{username}'")
    response = client.post(REFRESH, headers=HEADERS)
    assert response.json()["code"] == code
    assert "set-cookie" not in response.headers
    assert client.post(REFRESH, headers=HEADERS).json()["code"] == 10003


def test_refresh_outage_and_deadline(services):
    client, _ = services
    state = client.app.state
    with patch("app.services.sessions.SESSION_TTL", 120):
        start_session(client, "short_session")
    for target in ("mget", "eval"):
        with patch.object(state.redis, target, side_effect=ConnectionError):
            failed = client.post(REFRESH, headers=HEADERS)
        assert failed.status_code == 503 and "set-cookie" not in failed.headers
    response = client.post(REFRESH, headers=HEADERS)
    assert 0 < response.json()["data"]["expires_in"] <= 120
    assert (
        0
        < int(response.headers["set-cookie"].split("Max-Age=")[1].split(";")[0])
        <= 120
    )


LOGOUT = "/api/v1/auth/logout"


def test_logout_only_current_session(services):
    client, _ = services
    start_session(client, "logout_user")
    other = login(client, "logout_user").json()["data"]["access_token"]
    current = login(client, "logout_user")
    access = current.json()["data"]["access_token"]
    cookie = current.cookies["refresh_token"]

    response = client.post(
        LOGOUT, headers=HEADERS | {"Authorization": "Bearer expired"}
    )
    assert response.status_code == 200 and response.json()["data"] is None
    assert "refresh_token" not in client.cookies
    assert (
        client.get(
            "/private", headers={"Authorization": f"Bearer {access}"}
        ).status_code
        == 401
    )
    assert (
        client.get("/private", headers={"Authorization": f"Bearer {other}"}).status_code
        == 200
    )
    old = HEADERS | {"Cookie": f"refresh_token={cookie}"}
    assert client.post(REFRESH, headers=old).json()["code"] == 10003
    assert client.post(LOGOUT, headers=old).status_code == 200
    assert client.post(LOGOUT, headers=HEADERS).status_code == 200


def test_logout_retry_after_redis_failure(services):
    client, _ = services
    cookie = start_session(client, "logout_retry")
    with patch.object(client.app.state.redis, "eval", side_effect=ConnectionError):
        failed = client.post(LOGOUT, headers=HEADERS)
    assert failed.status_code == 503 and failed.json()["code"] == 50001
    assert "set-cookie" not in failed.headers
    assert client.cookies["refresh_token"] == cookie
    assert client.post(LOGOUT, headers=HEADERS).status_code == 200
    assert "refresh_token" not in client.cookies
