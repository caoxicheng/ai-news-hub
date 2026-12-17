"""使用隔离的 MySQL 和 Redis 验证站内消息。"""

from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from mysql_registration import PASSWORD, login, query
from mysql_registration import services as services  # noqa: PLC0414 - 注册共享 pytest fixture

from app.repositories import notifications

PATH = "/api/v1/users/me/notifications"
COUNT = PATH + "/unread-count"
ALL = PATH + "/read-all"


def reader(client, username):
    response = client.post(
        "/api/v1/auth/register", json={"username": username, "password": PASSWORD}
    )
    assert response.status_code == 201
    token = login(client, username).json()["data"]["access_token"]
    return int(response.json()["data"]["id"]), {"Authorization": f"Bearer {token}"}


def count(client, headers):
    response = client.get(COUNT, headers=headers)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    return response.json()["data"]["count"]


def add_notice(mysql, uid, title, content="测试正文"):
    # 固定创建时间，确保翻页时使用 ID 打破同秒排序的平局。
    return query(
        mysql,
        f"""INSERT INTO notifications (user_id,type,title,content,created_at)
        VALUES ({uid},1,'{title}','{content}','2025-01-01'); SELECT LAST_INSERT_ID();""",
    )


def test_notification_access(services):
    client, _ = services
    for method, path in [
        ("GET", PATH),
        ("GET", COUNT),
        ("GET", PATH + "/1"),
        ("PATCH", ALL),
        ("PATCH", PATH + "/1/read"),
        ("DELETE", PATH + "/1"),
    ]:
        assert client.request(method, path).status_code == 401
    _, headers = reader(client, "notice_access")
    for invalid in ("0", "-1", str(2**64), "invalid"):
        assert client.get(f"{PATH}/{invalid}", headers=headers).status_code == 422
    for size in (0, 51):
        assert (
            client.get(PATH, headers=headers, params={"page_size": size}).status_code
            == 422
        )


def test_notification_inbox(services):
    client, mysql = services
    uid, first = reader(client, "notice_first")
    _, second = reader(client, "notice_second")
    (welcome,) = client.get(PATH, headers=first).json()["data"]["items"]
    assert welcome["type"] == 1 and count(client, first) == 1
    text = "测试🌟" * 30
    older = add_notice(mysql, uid, "较早")
    newer = add_notice(mysql, uid, "较晚", text)
    query(mysql, f"UPDATE user_settings SET notification_enabled=0 WHERE user_id={uid}")
    assert count(client, first) == 3 and count(client, second) == 1
    response = client.get(PATH, headers=first, params={"page_size": 2})
    assert response.headers["cache-control"] == "private, no-store"
    page = response.json()["data"]
    assert page["has_more"] and page["page_size"] == 2
    assert [i["id"] for i in page["items"]] == [welcome["id"], newer]
    item = page["items"][1]
    assert item["preview"] == text[:80] and "content" not in item
    assert item["read_at"] is None and not item["is_read"]
    token = page["next_cursor"]
    for auth, cursor in [(first, "!!!"), (first, ""), (second, token)]:
        invalid = client.get(PATH, headers=auth, params={"cursor": cursor})
        assert invalid.status_code == 400 and invalid.json()["code"] == 40005
    last = client.get(PATH, headers=first, params={"cursor": token}).json()["data"]
    assert [i["id"] for i in last["items"]] == [older]
    assert not last["has_more"] and last["next_cursor"] is None

    path = f"{PATH}/{newer}"
    detail = client.get(path, headers=first)
    assert detail.headers["cache-control"] == "private, no-store"
    data = detail.json()["data"]
    assert data["content"] == text and "preview" not in data and not data["is_read"]
    assert count(client, first) == 3
    for auth, target in [(second, path), (first, PATH + "/999999")]:
        for denied in (
            client.get(target, headers=auth),
            client.patch(target + "/read", headers=auth),
        ):
            assert denied.status_code == 404 and denied.json()["code"] == 31001
        assert client.delete(target, headers=auth).status_code == 200
    assert count(client, first) == 3

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(
            pool.map(lambda _: client.patch(path + "/read", headers=first), range(4))
        )
    assert all(r.status_code == 200 for r in results)
    states = [r.json()["data"] for r in results]
    assert all(state == states[0] for state in states)
    assert (
        states[0]["id"] == newer
        and states[0]["is_read"]
        and states[0]["read_at"].endswith("Z")
    )
    assert count(client, first) == 2
    # 使用明显不同的时间，避免同秒重复写入导致误判。
    query(mysql, f"UPDATE notifications SET read_at='2025-01-02' WHERE id={int(newer)}")
    assert (
        client.patch(path + "/read", headers=first).json()["data"]["read_at"]
        == "2025-01-02T00:00:00Z"
    )
    items = client.get(PATH, headers=first).json()["data"]["items"]
    assert [i["id"] for i in items] == [welcome["id"], newer, older]
    assert items[1]["is_read"] and count(client, first) == 2
    assert client.patch(ALL, headers=first).json()["data"] == {"updated_count": 2}
    assert client.patch(ALL, headers=first).json()["data"] == {"updated_count": 0}
    assert (
        client.get(path, headers=first).json()["data"]["read_at"]
        == "2025-01-02T00:00:00Z"
    )
    assert count(client, first) == 0 and count(client, second) == 1
    assert client.delete(path, headers=first).status_code == 200
    assert count(client, first) == 0


def test_notification_delete(services):
    client, _ = services
    _, headers = reader(client, "notice_delete")
    (item,) = client.get(PATH, headers=headers).json()["data"]["items"]
    path = f"{PATH}/{item['id']}"
    for _ in range(2):
        response = client.delete(path, headers=headers)
        assert response.status_code == 200 and response.json()["data"] is None
    assert count(client, headers) == 0
    assert client.get(path, headers=headers).status_code == 404
    assert client.patch(path + "/read", headers=headers).status_code == 404
    assert client.get(PATH, headers=headers).json()["data"] == {
        "items": [],
        "page_size": 10,
        "has_more": False,
        "next_cursor": None,
    }


def test_notification_rollback_and_arrival(services):
    client, mysql = services
    uid, headers = reader(client, "notice_race")
    add_notice(mysql, uid, "第二条")
    original = notifications.mark_all_read

    async def fail_after_update(session, user_id):
        await original(session, user_id)
        raise OSError

    with patch.object(notifications, "mark_all_read", fail_after_update):
        assert client.patch(ALL, headers=headers).status_code == 503
    assert count(client, headers) == 2
    with ThreadPoolExecutor(max_workers=2) as pool:
        marking = pool.submit(client.patch, ALL, headers=headers)
        incoming = pool.submit(add_notice, mysql, uid, "同时到达")
        incoming.result()
        updated = marking.result().json()["data"]["updated_count"]
    assert updated in (2, 3)
    assert updated + count(client, headers) == 3
