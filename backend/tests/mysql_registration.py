"""显式运行，在两个临时容器中验证认证与用户资料。"""

import asyncio
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, contextmanager
from io import BytesIO
from secrets import token_hex
from time import sleep
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import SecretStr
from redis.exceptions import ConnectionError

from app.core.config import Settings
from app.core.passwords import verify_password
from app.db.session import DatabaseUnavailable, transaction
from app.main import create_app
from app.models import Notification, UserSettings

ME = "/api/v1/users/me"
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
            'MYSQL_PWD="$MYSQL_PASSWORD" mysql --default-character-set=utf8mb4 -h 127.0.0.1 -u "$MYSQL_USER" -BN "$MYSQL_DATABASE"',
        ],
        input=sql,
        text=True,
        stderr=subprocess.PIPE,
    ).strip()


@pytest.fixture(scope="module")
def services(tmp_path_factory):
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
            "login_ip_limit": 100,
        }
        subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            check=True,
            env=os.environ
            | {f"AI_NEWS_{k.upper()}": str(v) for k, v in config.items()},
        )
        settings = Settings(
            _env_file=None,
            avatar_dir=tmp_path_factory.mktemp("avatars"),
            jwt_secret=token_hex(32),
            trusted_origins=(ORIGIN,),
            **config,
        )
        app = create_app(settings)
        app.state.test_settings = settings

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
    profile = client.get(ME, headers=headers)
    assert profile.status_code == 200
    assert profile.headers["cache-control"] == "no-store"
    info = profile.json()["data"]
    assert info.pop("created_at").endswith("Z")
    assert info.pop("last_login_at").endswith("Z")
    assert info == data["user"] | {"email": None, "phone": None}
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
    assert client.get(ME, headers=headers).status_code == 200
    replay = client.post(REFRESH, headers=HEADERS | {"Cookie": f"refresh_token={old}"})
    assert replay.status_code == 400 and replay.json()["code"] == 10003
    assert client.get(ME, headers=headers).status_code == 401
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
        client.get(ME, headers={"Authorization": f"Bearer {access}"}).status_code == 401
    )
    assert (
        client.get(ME, headers={"Authorization": f"Bearer {other}"}).status_code == 200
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


def test_profile_uses_bearer_identity(services):
    client, _ = services
    start_session(client, "reader_one")
    first = login(client, "reader_one").json()["data"]
    start_session(client, "reader_two")
    second = login(client, "reader_two").json()["data"]
    assert client.get(ME).json()["code"] == 10001
    response = client.get(
        ME,
        params={"user_id": second["user"]["id"]},
        headers={"Authorization": "Bearer " + first["access_token"]},
    )
    assert response.json()["data"]["id"] == first["user"]["id"]
    assert response.json()["data"]["username"] == "reader_one"


def test_edit_profile(services):
    client, _ = services

    def account(name):
        assert (
            client.post(PATH, json={"username": name, "password": PASSWORD}).status_code
            == 201
        )
        return {
            "Authorization": "Bearer "
            + login(client, name).json()["data"]["access_token"]
        }

    first, second = account("edit_one"), account("edit_two")
    before = client.get(ME, headers=first).json()["data"]
    other = client.get(ME, headers=second).json()["data"]
    target = "中文 😊" + "新" * 26
    for nickname in ("金", target, target):
        response = client.patch(
            ME,
            headers=first,
            params={"user_id": other["id"]},
            json={"nickname": "　 " + nickname + "  "},
        )
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert response.json()["data"] == before | {"nickname": nickname}
        assert client.get(ME, headers=first).json()["data"] == response.json()["data"]
    assert client.get(ME, headers=second).json()["data"] == other
    assert (
        client.patch(ME, headers=second, json={"nickname": target}).status_code == 200
    )

    with patch("app.repositories.users.find_profile", side_effect=OSError):
        failed = client.patch(ME, headers=first, json={"nickname": "不应保存"})
    assert failed.status_code == 503
    assert client.get(ME, headers=first).json()["data"]["nickname"] == target


AVATAR = ME + "/avatar"


def test_avatar_replacement(services):
    client, _ = services
    assert client.put(AVATAR).status_code == 401
    start_session(client, "avatar_user")
    token = login(client, "avatar_user").json()["data"]["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    directory = client.app.state.avatar_dir

    def upload(color):
        buf = BytesIO()
        Image.new("RGB", (80, 45), color).save(buf, "PNG")
        return client.put(
            AVATAR,
            headers=headers,
            files={"file": ("../../bad.png", buf.getvalue(), "image/png")},
        )

    def current():
        return client.get(ME, headers=headers).json()["data"]["avatar"]

    first = upload("red")
    assert first.status_code == 200, first.text
    old = first.json()["data"]["avatar"]
    assert old.startswith("/uploads/avatars/") and "bad.png" not in old
    assert old == current()
    with patch("app.repositories.users.replace_avatar", side_effect=OSError):
        assert upload("yellow").status_code == 503
    assert current() == old and len(list(directory.iterdir())) == 1
    assert client.get(old).status_code == 200
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(upload, ["blue", "green"]))
    assert all(r.status_code == 200 for r in responses)
    path = current()
    assert path in {r.json()["data"]["avatar"] for r in responses}
    assert client.get(old).status_code == 404
    assert len(list(directory.iterdir())) == 1
    image = client.get(path)
    assert image.status_code == 200 and image.headers["content-type"] == "image/webp"
    assert Image.open(BytesIO(image.content)).size == (256, 256)
    with patch.object(client.app.state, "avatar_limit", 1):
        assert upload("white").status_code == 429


def test_avatar_rejected(services):
    client, _ = services
    start_session(client, "bad_avatar")
    token = login(client, "bad_avatar").json()["data"]["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    for content, status, code in [
        (b"GIF89a", 415, 20004),
        (b"\xff\xd8bad", 422, 20005),
        (b"x" * (5 * 1024 * 1024 + 1), 413, 20003),
    ]:
        response = client.put(
            AVATAR,
            headers=headers,
            files={"file": ("photo.jpg", content, "image/jpeg")},
        )
        assert response.status_code == status and response.json()["code"] == code
    duplicate = [("file", ("a.png", b"test", "image/png"))] * 2
    assert client.put(AVATAR, headers=headers, files=duplicate).status_code == 422
    assert (
        client.put(
            AVATAR, headers=headers, files={"other": ("a.png", b"test")}
        ).status_code
        == 422
    )
    assert client.get(ME, headers=headers).json()["data"]["avatar"] is None


def test_avatar_commit_response_lost(services):
    client, _ = services
    start_session(client, "avatar_commit")
    access = login(client, "avatar_commit").json()["data"]["access_token"]
    headers = {"Authorization": f"Bearer {access}"}
    image = BytesIO()
    Image.new("RGB", (20, 20), "green").save(image, "WEBP")

    @asynccontextmanager
    async def lost_response(session):
        async with transaction(session):
            yield
        raise DatabaseUnavailable

    transactions = iter((lost_response, transaction))
    with patch(
        "app.services.avatars.transaction",
        side_effect=lambda session: next(transactions)(session),
    ):
        failed = client.put(
            AVATAR,
            headers=headers,
            files={"file": ("test.webp", image.getvalue(), "image/webp")},
        )
    assert failed.status_code == 503
    path = client.get(ME, headers=headers).json()["data"]["avatar"]
    assert path and client.get(path).status_code == 200


CHANGE = ME + "/password"
NEW_PASSWORD = "  读者新密码 2026-12 test!  "
CHANGE_BODY = {"old_password": PASSWORD, "new_password": NEW_PASSWORD}


def password_account(client, username):
    created = client.post(PATH, json={"username": username, "password": PASSWORD})
    assert created.status_code == 201
    signed = login(client, username)
    access = signed.json()["data"]["access_token"]
    return HEADERS | {"Authorization": f"Bearer {access}"}, signed.cookies[
        "refresh_token"
    ]


def test_change_password(services):
    client, mysql = services
    headers, first = password_account(client, "pw_devices")
    second = login(client, "pw_devices")
    other = HEADERS | {
        "Authorization": "Bearer " + second.json()["data"]["access_token"]
    }
    uid = second.json()["data"]["user"]["id"]
    query(
        mysql,
        f"UPDATE user_settings SET notification_enabled=0 WHERE user_id={int(uid)}",
    )
    response = client.put(CHANGE, headers=headers, json=CHANGE_BODY)
    assert response.status_code == 200 and response.json()["data"] is None
    assert response.headers["cache-control"] == "no-store"
    assert "Max-Age=0" in response.headers["set-cookie"]
    assert "refresh_token" not in client.cookies
    assert query(mysql, f"SELECT auth_version FROM users WHERE id={int(uid)}") == "2"
    assert (
        query(
            mysql,
            f"SELECT COUNT(*) FROM notifications WHERE user_id={int(uid)} AND type=2",
        )
        == "1"
    )
    assert not client.portal.call(
        client.app.state.redis.exists, f"auth:user_sessions:{uid}"
    )
    for device, cookie in [(headers, first), (other, second.cookies["refresh_token"])]:
        assert client.get(ME, headers=device).json()["code"] == 10007
        assert (
            client.post(
                REFRESH, headers=HEADERS | {"Cookie": f"refresh_token={cookie}"}
            ).json()["code"]
            == 10003
        )
    assert login(client, "pw_devices").json()["code"] == 10006
    assert login(client, "pw_devices", NEW_PASSWORD).status_code == 200


def test_password_errors(services):
    client, _ = services
    headers, _ = password_account(client, "pw_errors")
    for body, status, code in [
        ({"old_password": "wrong"}, 400, 20002),
        ({"new_password": PASSWORD}, 422, 20006),
        ({"new_password": "short"}, 422, 40001),
        ({"new_password": "abcdefghijklmno"}, 422, 40001),
        ({"user_id": 123}, 422, 40001),
    ]:
        response = client.put(CHANGE, headers=headers, json=CHANGE_BODY | body)
        assert response.status_code == status and response.json()["code"] == code
        assert "set-cookie" not in response.headers
        assert NEW_PASSWORD not in response.text and PASSWORD not in response.text
    with patch.object(client.app.state, "password_change_limit", 2):
        assert client.put(CHANGE, headers=headers, json=CHANGE_BODY).status_code == 429
    assert client.get(ME, headers=headers).status_code == 200


def test_password_notice_rollback(services):
    client, _ = services
    headers, _ = password_account(client, "pw_rollback")
    with patch("app.repositories.users.add_password_notice", side_effect=OSError):
        failed = client.put(CHANGE, headers=headers, json=CHANGE_BODY)
    assert failed.status_code == 503 and "set-cookie" not in failed.headers
    assert client.get(ME, headers=headers).status_code == 200
    assert login(client, "pw_rollback").status_code == 200


def test_password_cleanup_failure(services):
    client, _ = services
    headers, old = password_account(client, "pw_cleanup")
    with patch.object(
        client.app.state.redis, "sscan_iter", side_effect=ConnectionError
    ):
        response = client.put(CHANGE, headers=headers, json=CHANGE_BODY)
    assert response.status_code == 200
    assert client.get(ME, headers=headers).json()["code"] == 10007
    replay = client.post(REFRESH, headers=HEADERS | {"Cookie": f"refresh_token={old}"})
    assert replay.json()["code"] == 10003
    assert login(client, "pw_cleanup", NEW_PASSWORD).status_code == 200


def test_concurrent_password_change(services):
    client, mysql = services
    headers, _ = password_account(client, "pw_race")

    def change(suffix):
        return client.put(
            CHANGE,
            headers=headers,
            json=CHANGE_BODY | {"new_password": NEW_PASSWORD + suffix},
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(change, ["1", "2"]))
    assert sorted(r.json()["code"] for r in responses) == [0, 10007]
    assert (
        query(
            mysql,
            "SELECT u.auth_version,COUNT(*) FROM users u JOIN notifications n ON u.id=n.user_id WHERE u.username='pw_race' AND n.type=2 GROUP BY u.auth_version",
        )
        == "2\t1"
    )


def test_news_import(services):
    from scripts.seed_news import NOTICE, seed

    client, mysql = services
    settings = client.app.state.test_settings
    for name in ("news_on", "news_off"):
        assert (
            client.post(PATH, json={"username": name, "password": PASSWORD}).status_code
            == 201
        )
    query(
        mysql,
        "UPDATE user_settings SET notification_enabled=0 WHERE user_id=(SELECT id FROM users WHERE username='news_off')",
    )
    client.portal.call(client.app.state.redis.delete, "news:categories")
    client.portal.call(client.app.state.redis.set, "news:missing:10001", "1")
    client.portal.call(client.app.state.redis.set, "other:key", "keep")
    assert asyncio.run(seed(settings, notices=False)) == (8, 400, 0, 1)
    assert client.portal.call(client.app.state.redis.get, "other:key") == "keep"
    query(mysql, "UPDATE news SET status=0,view_count=77777 WHERE id=10001")
    query(mysql, "UPDATE categories SET is_enabled=0 WHERE id=108")
    assert asyncio.run(seed(settings))[2] > 0
    assert asyncio.run(seed(settings)) == (0, 0, 0, 0)
    assert query(mysql, "SELECT COUNT(*) FROM news") == "400"
    assert (
        query(mysql, "SELECT COUNT(*) FROM news WHERE status=0 AND view_count=77777")
        == "1"
    )
    assert (
        query(
            mysql,
            "SELECT COUNT(*) FROM news n JOIN categories c ON c.id=n.category_id WHERE c.is_enabled=1 AND n.status=1",
        )
        == "349"
    )
    assert (
        query(mysql, "SELECT COUNT(*) FROM news WHERE title LIKE '%不存在的关键词%'")
        == "0"
    )
    assert (
        query(
            mysql,
            f"SELECT u.username FROM notifications n JOIN users u ON n.user_id=u.id WHERE u.username IN ('news_on','news_off') AND n.title='{NOTICE}'",
        )
        == "news_on"
    )
    query(mysql, "UPDATE news SET title='非种子新闻' WHERE id=10002")
    with pytest.raises(ValueError, match="新闻 ID 冲突"):
        asyncio.run(seed(settings))
    assert query(mysql, "SELECT title FROM news WHERE id=10002") == "非种子新闻"


def test_category_api(services):
    client, mysql = services
    path = "/api/v1/categories"
    redis = client.app.state.redis
    query(
        mysql,
        """INSERT INTO categories(id,name,sort_order,is_enabled) VALUES
        (501,'排序乙',2,1),(502,'排序甲',1,1),(503,'排序丙',2,1),(504,'未开放',1,0)""",
    )
    client.portal.call(redis.delete, "news:categories")
    first = client.get(path)
    assert first.status_code == 200
    assert first.json()["data"][:3] == [
        {"id": 502, "name": "排序甲"},
        {"id": 501, "name": "排序乙"},
        {"id": 503, "name": "排序丙"},
    ]
    assert all(item["id"] != 504 for item in first.json()["data"])
    assert 0 < client.portal.call(redis.ttl, "news:categories") <= 86400
    with patch("app.repositories.categories.list_enabled", side_effect=AssertionError):
        assert client.get(path).json() == first.json()
    with patch.object(redis, "get", side_effect=ConnectionError):
        assert client.get(path).json() == first.json()
