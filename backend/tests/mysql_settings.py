"""在隔离的 MySQL、Redis 中验证用户设置及跨模块行为。"""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from mysql_registration import (
    CHANGE,
    CHANGE_BODY,
    HEADERS,
    ME,
    NEW_PASSWORD,
    PASSWORD,
    PATH,
    login,
)
from mysql_registration import services as services  # noqa: PLC0414 - 注册共享 pytest fixture

from scripts.seed_news import seed

SETTINGS = ME + "/settings"
DEFAULTS = {"notification_enabled": True, "history_enabled": True}
OFF = {"notification_enabled": False, "history_enabled": False}


def sign_in(client, username, password=PASSWORD):
    token = login(client, username, password).json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


def register(client, username):
    response = client.post(PATH, json={"username": username, "password": PASSWORD})
    assert response.status_code == 201
    return sign_in(client, username)


def read(client, headers):
    result = client.get(SETTINGS, headers=headers)
    assert result.status_code == 200
    assert result.headers["cache-control"] == "private, no-store"
    data = result.json()["data"]
    assert all(type(value) is bool for value in data.values())
    return data


def change(client, headers, values):
    result = client.patch(SETTINGS, headers=headers, json=values)
    assert result.status_code == 200
    assert result.headers["cache-control"] == "private, no-store"
    return result.json()["data"]


def test_settings_contract(services):
    client, _ = services
    assert client.get(SETTINGS).status_code == 401
    assert client.patch(SETTINGS, json=OFF).status_code == 401
    first = register(client, "prefs_first")
    second = register(client, "prefs_second")
    assert read(client, first) == DEFAULTS
    for body in [
        {},
        {"user_id": 1},
        {"history_enabled": False, "extra": True},
        {"notification_enabled": None},
        {"history_enabled": None},
        {"history_enabled": "false"},
        {"notification_enabled": "true"},
        {"history_enabled": 0},
        {"notification_enabled": 1},
        {"notification_enabled": False, "history_enabled": None},
    ]:
        failed = client.patch(SETTINGS, headers=first, json=body)
        assert failed.status_code == 422 and failed.json()["code"] == 40001
    assert read(client, first) == DEFAULTS
    for _ in range(2):
        assert change(client, first, {"history_enabled": False}) == DEFAULTS | {
            "history_enabled": False
        }
    assert change(client, first, {"notification_enabled": False}) == OFF
    assert read(client, first) == OFF
    assert read(client, second) == DEFAULTS
    assert change(client, first, DEFAULTS) == DEFAULTS


def test_settings_missing_and_rollback(services, caplog):
    client, _ = services
    with patch("app.repositories.users.add_default_settings"):
        missing = register(client, "prefs_missing")
    for response in (
        client.get(SETTINGS, headers=missing),
        client.patch(SETTINGS, headers=missing, json=OFF),
    ):
        assert response.status_code == 500 and response.json()["code"] == 50000
    assert "用户设置记录缺失" in caplog.text
    assert client.get(SETTINGS, headers=missing).status_code == 500
    headers = register(client, "prefs_rollback")
    with patch("app.repositories.settings.find_settings", side_effect=OSError):
        assert client.patch(SETTINGS, headers=headers, json=OFF).status_code == 503
    assert read(client, headers) == DEFAULTS


def test_settings_concurrent_devices(services):
    client, _ = services
    first = register(client, "prefs_devices")
    second = sign_in(client, "prefs_devices")
    with ThreadPoolExecutor(max_workers=2) as pool:
        notifications = pool.submit(
            change, client, first, {"notification_enabled": False}
        )
        history = pool.submit(change, client, second, {"history_enabled": False})
        assert notifications.result()["notification_enabled"] is False
        assert history.result()["history_enabled"] is False
    assert read(client, first) == read(client, second) == OFF


def test_settings_history(services):
    client, _ = services
    headers = register(client, "prefs_history")
    asyncio.run(seed(client.app.state.test_settings, notices=False))
    path = "/api/v1/news/10001/views"
    other = "/api/v1/news/10002/views"

    def items():
        return client.get(ME + "/history", headers=headers).json()["data"]["items"]

    assert client.post(path, headers=headers).status_code == 200
    with ThreadPoolExecutor(max_workers=2) as pool:
        view = pool.submit(client.post, path, headers=headers)
        disable = pool.submit(change, client, headers, {"history_enabled": False})
        assert disable.result()["history_enabled"] is False
        assert view.result().status_code == 200
    (old,) = items()
    assert old["news_id"] == "10001" and old["view_count"] in (1, 2)
    assert client.post(other, headers=headers).status_code == 200
    assert items() == [old]
    change(client, headers, {"history_enabled": True})
    assert items() == [old]
    assert client.post(other, headers=headers).status_code == 200
    latest, previous = items()
    assert latest["news_id"] == "10002" and latest["view_count"] == 1
    assert previous == old


def test_settings_notifications(services):
    client, _ = services
    name = "prefs_notices"
    headers = register(client, name)
    enabled = register(client, "prefs_control")

    def inbox(auth):
        return client.get(ME + "/notifications", headers=auth).json()["data"]["items"]

    (welcome,) = inbox(headers)
    change(client, headers, {"notification_enabled": False})
    asyncio.run(seed(client.app.state.test_settings))
    assert len(inbox(enabled)) == 2
    assert inbox(headers) == [welcome]
    result = client.put(CHANGE, headers=HEADERS | headers, json=CHANGE_BODY)
    assert result.status_code == 200
    headers = sign_in(client, name, NEW_PASSWORD)
    security, old = inbox(headers)
    assert security["type"] == 2 and old == welcome
    change(client, headers, {"notification_enabled": True})
    assert inbox(headers) == [security, welcome]
