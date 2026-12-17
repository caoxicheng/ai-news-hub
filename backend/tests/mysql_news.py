"""单独运行时复用临时 MySQL、Redis 容器，不修改开发库。"""

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from itertools import pairwise
from unittest.mock import patch

from mysql_registration import PASSWORD, login, query
from mysql_registration import services as services  # noqa: PLC0414 - 注册共享 pytest fixture
from redis.exceptions import ConnectionError

from app.db.session import transaction
from scripts.seed_news import seed

PATH = "/api/v1/news"
FAVORITES = "/api/v1/users/me/favorites"


def test_news_feed(services):
    client, mysql = services
    redis = client.app.state.redis
    asyncio.run(seed(client.app.state.test_settings, notices=False))
    first = client.get(PATH).json()["data"]
    assert len(first["items"]) == 10 and first["has_more"]
    assert 0 < client.portal.call(redis.ttl, "news:list:recommended:first") <= 300
    with patch("app.repositories.news.list_news", side_effect=AssertionError):
        assert client.get(PATH).json()["data"] == first
    with patch.object(redis, "get", side_effect=ConnectionError):
        assert client.get(PATH).json()["data"] == first
    client.portal.call(redis.set, "news:list:recommended:first", "bad")
    with patch.object(redis, "set", side_effect=ConnectionError):
        assert client.get(PATH).json()["data"] == first
    assert client.get(PATH).json()["data"] == first
    assert (
        client.get(
            PATH, params={"category_id": 101, "cursor": first["next_cursor"]}
        ).json()["code"]
        == 40005
    )

    params = {"category_id": 101}
    page = client.get(PATH, params=params).json()["data"]
    assert 0 < client.portal.call(redis.ttl, "news:list:category:101:first") <= 300
    ids = []
    with (
        patch.object(redis, "get", side_effect=AssertionError),
        patch.object(redis, "set", side_effect=AssertionError),
    ):
        while True:
            assert all(
                item["category_id"] == 101 and "content" not in item
                for item in page["items"]
            )
            ids.extend(item["id"] for item in page["items"])
            assert len(ids) <= 50
            if not page["has_more"]:
                assert page["next_cursor"] is None
                break
            page = client.get(
                PATH, params=params | {"cursor": page["next_cursor"]}
            ).json()["data"]
        assert (
            ids
            == query(
                mysql,
                "SELECT id FROM news WHERE category_id=101 ORDER BY published_at DESC,id DESC",
            ).splitlines()
        )
        assert len(ids) == 50
        assert (
            len(client.get(PATH, params={"page_size": 50}).json()["data"]["items"])
            == 50
        )
        result = client.get(
            PATH, params={"category_id": 102, "keyword": " AI "}
        ).json()["data"]
        assert result["items"] and all(
            "AI" in x["title"] and x["category_id"] == 102 for x in result["items"]
        )
        for key in ("%", "_", "不存在的关键词"):
            assert client.get(PATH, params={"keyword": key}).json()["data"] == {
                "items": [],
                "page_size": 10,
                "has_more": False,
                "next_cursor": None,
            }

    removed = int(first["items"][0]["id"])
    query(mysql, f"UPDATE news SET status=0 WHERE id={removed}")
    updated = client.get(PATH).json()["data"]["items"]
    assert len(updated) == 10 and str(removed) not in {item["id"] for item in updated}
    query(mysql, "UPDATE categories SET is_enabled=0 WHERE id=101")
    for cid in [101, 999]:
        response = client.get(PATH, params={"category_id": cid})
        assert response.status_code == 404 and response.json()["code"] == 30002
    assert all(
        x["category_id"] != 101 for x in client.get(PATH).json()["data"]["items"]
    )


def test_hot_news(services):
    client, mysql = services
    redis = client.app.state.redis
    asyncio.run(seed(client.app.state.test_settings, notices=False))
    path = PATH + "/hot"

    def fetch():
        response = client.get(path)
        assert response.status_code == 200
        data = response.json()["data"]
        assert all("content" not in item for item in data)
        return data

    def check_ranking():
        items = fetch()
        ids = query(
            mysql,
            """
            SELECT n.id FROM news n JOIN categories c ON c.id=n.category_id
            WHERE n.status=1 AND c.is_enabled=1
            ORDER BY n.view_count DESC,n.id DESC LIMIT 20
        """,
        ).splitlines()
        assert [item["id"] for item in items] == ids
        assert len(items) == 20
        return items

    first = check_ranking()
    assert any(
        a["view_count"] == b["view_count"] and int(a["id"]) > int(b["id"])
        for a, b in pairwise(first)
    )
    assert 0 < client.portal.call(redis.ttl, "news:hot") <= 300
    with patch("app.repositories.news.list_hot", side_effect=AssertionError):
        assert fetch() == first
    with patch.object(redis, "get", side_effect=ConnectionError):
        assert fetch() == first
    client.portal.call(redis.set, "news:hot", "bad")
    with patch.object(redis, "set", side_effect=ConnectionError):
        assert fetch() == first
    assert fetch() == first

    removed = int(first[0]["id"])
    query(mysql, f"UPDATE news SET status=0 WHERE id={removed}")
    try:
        updated = check_ranking()
        assert updated[0]["id"] == first[1]["id"]
        disabled = updated[0]["category_id"]
        query(mysql, f"UPDATE categories SET is_enabled=0 WHERE id={disabled}")
        try:
            assert all(item["category_id"] != disabled for item in check_ranking())
        finally:
            query(mysql, f"UPDATE categories SET is_enabled=1 WHERE id={disabled}")
    finally:
        query(mysql, f"UPDATE news SET status=1 WHERE id={removed}")
        client.portal.call(redis.delete, "news:hot")


def test_detail_visibility_and_favorites(services):
    client, mysql = services
    asyncio.run(seed(client.app.state.test_settings, notices=False))
    redis = client.app.state.redis
    path = PATH + "/10052"
    key = "news:detail:10052"

    _, first = view_reader(client, "detail_first")
    _, second = view_reader(client, "detail_second")
    assert client.put(FAVORITES + "/10052", headers=first).status_code == 201
    count = int(query(mysql, "SELECT view_count FROM news WHERE id=10052"))
    response = client.get(path, headers=first)
    assert (
        response.status_code == 200 and "no-store" in response.headers["cache-control"]
    )
    data = response.json()["data"]
    assert data["is_favorited"] is True and data["view_count"] == count
    assert data["content"] and data["published_at"].endswith("Z")
    cached = json.loads(client.portal.call(redis.get, key))
    assert set(cached) == set(data) - {"is_favorited", "view_count"}
    assert 0 < client.portal.call(redis.ttl, key) <= 1800
    with patch("app.repositories.news.published_article", side_effect=AssertionError):
        for headers in (second, {}):
            assert client.get(path, headers=headers).json()["data"] == data | {
                "is_favorited": False
            }
        assert client.get(path, headers=first).json()["data"] == data
    assert int(query(mysql, "SELECT view_count FROM news WHERE id=10052")) == count
    assert (
        query(mysql, "SELECT COUNT(*) FROM browsing_history WHERE news_id=10052") == "0"
    )
    with patch.object(redis, "get", side_effect=ConnectionError):
        assert client.get(path).json()["data"] == data | {"is_favorited": False}
    client.portal.call(redis.set, key, json.dumps(data))
    assert client.get(path).json()["data"]["is_favorited"] is False
    assert "is_favorited" not in json.loads(client.portal.call(redis.get, key))

    query(mysql, "UPDATE categories SET is_enabled=0 WHERE id=102")
    try:
        query(mysql, "UPDATE news SET view_count=0 WHERE id=10052")
        assert client.get(path).json()["data"]["view_count"] == 0
        query(mysql, "UPDATE news SET status=0 WHERE id=10052")
        for url in (path, PATH + "/999999"):
            denied = client.get(url)
            assert denied.status_code == 404 and denied.json()["code"] == 30001
    finally:
        query(mysql, f"UPDATE news SET view_count={count},status=1 WHERE id=10052")
        query(mysql, "UPDATE categories SET is_enabled=1 WHERE id=102")


def test_related_news(services):
    client, mysql = services
    redis = client.app.state.redis
    path = PATH + "/90007/related"
    key = "news:related:90007"
    query(
        mysql,
        """
        INSERT INTO categories (id,name) VALUES (901,'同类推荐测试'),(902,'单篇测试');
        INSERT INTO news (id,category_id,title,content,cover_images,source,status,published_at)
        VALUES
        (90001,901,'甲','正文','[]','测试',1,'2020-01-02'),
        (90002,901,'乙','正文','[]','测试',1,'2020-01-01'),
        (90003,901,'丙','正文','[]','测试',1,'2020-01-02'),
        (90004,901,'丁','正文','[]','测试',1,'2020-01-02'),
        (90005,901,'戊','正文','[]','测试',1,'2020-01-02'),
        (90006,901,'己','正文','[]','测试',1,'2020-01-02'),
        (90007,901,'当前文章','正文','[]','测试',1,'2020-01-03'),
        (90008,902,'其他分类','正文','[]','测试',1,'2020-01-04');
    """,
    )

    def ids():
        result = client.get(path)
        assert result.status_code == 200
        items = result.json()["data"]
        assert all(row["category_id"] == 901 and "content" not in row for row in items)
        return [int(row["id"]) for row in items]

    expected = [90006, 90005, 90004, 90003, 90001]
    assert ids() == expected
    assert 0 < client.portal.call(redis.ttl, key) <= 900
    with patch("app.repositories.news.list_news", side_effect=AssertionError):
        assert ids() == expected
    with patch.object(redis, "get", side_effect=ConnectionError):
        assert ids() == expected
    assert client.get(PATH + "/90008/related").json()["data"] == []
    query(mysql, "UPDATE news SET status=0 WHERE id=90006")
    assert ids() == [90005, 90004, 90003, 90001, 90002]
    query(mysql, "UPDATE news SET status=0 WHERE id=90005")
    assert ids() == [90004, 90003, 90001, 90002]
    query(mysql, "UPDATE categories SET is_enabled=0 WHERE id=901")
    assert ids() == []
    assert client.get(PATH + "/90007").status_code == 200
    query(mysql, "UPDATE news SET status=0 WHERE id=90007")
    for url in (path, PATH + "/999999/related"):
        response = client.get(url)
        assert response.status_code == 404 and response.json()["code"] == 30001


def view_reader(client, username):
    created = client.post(
        "/api/v1/auth/register", json={"username": username, "password": PASSWORD}
    )
    assert created.status_code == 201
    token = login(client, username).json()["data"]["access_token"]
    return int(created.json()["data"]["id"]), {"Authorization": f"Bearer {token}"}


def test_report_views(services):
    client, mysql = services
    asyncio.run(seed(client.app.state.test_settings, notices=False))
    uid, headers = view_reader(client, "view_reader")
    detail = PATH + "/10301"
    url = detail + "/views"
    before = client.get(detail).json()["data"]["view_count"]
    history_sql = f"SELECT view_count,created_at,last_viewed_at FROM browsing_history WHERE news_id=10301 AND user_id={uid}"
    guest = client.post(url)
    assert guest.status_code == 200 and guest.json()["data"] is None
    assert (
        query(mysql, "SELECT COUNT(*) FROM browsing_history WHERE news_id=10301") == "0"
    )
    assert client.post(url, headers=headers).status_code == 200
    first = query(mysql, history_sql).split("\t")
    assert first[0] == "1" and first[1] == first[2]
    assert client.post(url, headers=headers).status_code == 200
    second = query(mysql, history_sql).split("\t")
    assert second[0] == "2" and second[1] == first[1] and second[2] > first[2]

    query(mysql, f"UPDATE user_settings SET history_enabled=0 WHERE user_id={uid}")
    assert client.post(url, headers=headers).status_code == 200
    assert query(mysql, history_sql).split("\t") == second
    assert client.get(detail).json()["data"]["view_count"] == before + 4
    assert client.post(PATH + "/10304/views", headers=headers).status_code == 200
    assert (
        query(
            mysql,
            f"SELECT COUNT(*) FROM browsing_history WHERE user_id={uid} AND news_id=10304",
        )
        == "0"
    )
    with patch.object(client.app.state.redis, "eval", side_effect=ConnectionError):
        failed = client.post(url)
        assert failed.status_code == 503 and failed.json()["code"] == 50001
    with patch.object(client.app.state, "view_limit", 1):
        limited = client.post(url, headers=headers)
        assert limited.status_code == 429 and limited.json()["code"] == 40004
        assert int(limited.headers["retry-after"]) > 0
    assert client.get(detail).json()["data"]["view_count"] == before + 4


def test_concurrent_views_and_rollback(services):
    client, mysql = services
    asyncio.run(seed(client.app.state.test_settings, notices=False))
    uid, headers = view_reader(client, "view_race")
    detail = PATH + "/10302"
    url = detail + "/views"
    before = client.get(detail).json()["data"]["view_count"]
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda _: client.post(url, headers=headers), range(6)))
    assert [r.status_code for r in results] == [200] * 6
    history_sql = f"SELECT COUNT(*),SUM(view_count) FROM browsing_history WHERE user_id={uid} AND news_id=10302"
    assert query(mysql, history_sql) == "1\t6"
    with patch("app.repositories.history.upsert_view", side_effect=OSError):
        failed = client.post(url, headers=headers)
    assert failed.status_code == 503
    assert query(mysql, history_sql) == "1\t6"
    assert client.get(detail).json()["data"]["view_count"] == before + 6


def test_report_unavailable_news(services):
    client, mysql = services
    asyncio.run(seed(client.app.state.test_settings, notices=False))
    _, headers = view_reader(client, "view_denied")
    query(mysql, "UPDATE news SET status=0 WHERE id=10303")
    try:
        before = query(mysql, "SELECT view_count FROM news WHERE id=10303")
        for news_id in (10303, 999999):
            response = client.post(f"{PATH}/{news_id}/views", headers=headers)
            assert response.status_code == 404 and response.json()["code"] == 30001
        assert query(mysql, "SELECT view_count FROM news WHERE id=10303") == before
        assert (
            query(mysql, "SELECT COUNT(*) FROM browsing_history WHERE news_id=10303")
            == "0"
        )
    finally:
        query(mysql, "UPDATE news SET status=1 WHERE id=10303")


def test_favorite_put(services):
    client, mysql = services
    asyncio.run(seed(client.app.state.test_settings, notices=False))
    uid, first = view_reader(client, "fav_first")
    _, second = view_reader(client, "fav_second")
    path = FAVORITES + "/10063"
    before = query(mysql, f"SELECT COUNT(*) FROM notifications WHERE user_id={uid}")
    assert client.put(path).json()["code"] == 10001
    assert not client.get(PATH + "/10063", headers=first).json()["data"]["is_favorited"]
    created = client.put(path, headers=first)
    assert created.status_code == 201 and created.headers["location"] == path
    data = created.json()["data"]
    assert data == {
        "news_id": "10063",
        "is_favorited": True,
        "favorited_at": data["favorited_at"],
    }
    assert data["favorited_at"].endswith("Z")
    assert client.get(PATH + "/10063", headers=first).json()["data"]["is_favorited"]
    assert not client.get(PATH + "/10063", headers=second).json()["data"][
        "is_favorited"
    ]
    # 使用明确的历史时间，避免同秒内更新导致测试误判。
    query(
        mysql,
        f"UPDATE favorites SET created_at='2025-01-01 00:00:00' WHERE user_id={uid} AND news_id=10063",
    )
    again = client.put(path, headers=first)
    assert again.status_code == 200 and "location" not in again.headers
    assert again.json()["data"] == data | {"favorited_at": "2025-01-01T00:00:00Z"}
    assert client.put(path, headers=second).status_code == 201
    assert client.put(FAVORITES + "/10064", headers=first).status_code == 201
    assert query(mysql, "SELECT COUNT(*) FROM favorites WHERE news_id=10063") == "2"
    assert query(mysql, f"SELECT COUNT(*) FROM favorites WHERE user_id={uid}") == "2"
    assert (
        query(mysql, f"SELECT COUNT(*) FROM notifications WHERE user_id={uid}")
        == before
    )


def test_concurrent_favorites(services):
    client, mysql = services
    asyncio.run(seed(client.app.state.test_settings, notices=False))
    uid, headers = view_reader(client, "fav_parallel")
    path = FAVORITES + "/10065"
    with ThreadPoolExecutor(max_workers=6) as pool:
        responses = list(
            pool.map(lambda _: client.put(path, headers=headers), range(6))
        )
    assert sorted(r.status_code for r in responses) == [200] * 5 + [201]
    assert len({r.json()["data"]["favorited_at"] for r in responses}) == 1
    assert (
        query(
            mysql,
            f"SELECT COUNT(*) FROM favorites WHERE user_id={uid} AND news_id=10065",
        )
        == "1"
    )


def test_unavailable_favorite_and_rollback(services):
    client, mysql = services
    asyncio.run(seed(client.app.state.test_settings, notices=False))
    uid, headers = view_reader(client, "fav_failed")
    path = FAVORITES + "/10066"
    query(mysql, "UPDATE news SET status=0 WHERE id=10066")
    try:
        for target in (path, FAVORITES + "/999999"):
            response = client.put(target, headers=headers)
            assert response.status_code == 404 and response.json()["code"] == 30001
    finally:
        query(mysql, "UPDATE news SET status=1 WHERE id=10066")

    @asynccontextmanager
    async def fail_before_commit(session):
        async with transaction(session):
            yield
            raise OSError("模拟提交失败")

    with patch("app.services.favorites.transaction", fail_before_commit):
        result = client.put(path, headers=headers)
    assert result.status_code == 503 and "location" not in result.headers
    assert query(mysql, f"SELECT COUNT(*) FROM favorites WHERE user_id={uid}") == "0"


def test_cancel_favorite(services):
    client, mysql = services
    asyncio.run(seed(client.app.state.test_settings, notices=False))
    uid, first = view_reader(client, "remove_first")
    _, second = view_reader(client, "remove_second")
    path = FAVORITES + "/10067"
    detail = PATH + "/10067"

    def cancel():
        response = client.delete(path, headers=first)
        assert response.status_code == 200
        assert response.json()["data"] == {
            "news_id": "10067",
            "is_favorited": False,
            "favorited_at": None,
        }

    cancel()
    for headers in (first, second):
        assert client.put(path, headers=headers).status_code == 201
    assert client.put(FAVORITES + "/10068", headers=first).status_code == 201
    denied = client.delete(path)
    assert denied.status_code == 401 and denied.json()["code"] == 10001
    assert client.get(detail, headers=first).json()["data"]["is_favorited"]
    query(
        mysql,
        f"UPDATE favorites SET created_at='2025-01-01' WHERE user_id={uid} AND news_id=10067",
    )
    cancel()
    cancel()
    assert not client.get(detail, headers=first).json()["data"]["is_favorited"]
    assert client.get(detail, headers=second).json()["data"]["is_favorited"]
    assert query(mysql, f"SELECT news_id FROM favorites WHERE user_id={uid}") == "10068"
    again = client.put(path, headers=first)
    assert again.status_code == 201
    assert again.json()["data"]["favorited_at"] != "2025-01-01T00:00:00Z"
    query(mysql, "UPDATE news SET status=0 WHERE id=10067")
    try:
        cancel()
        assert (
            query(mysql, f"SELECT news_id FROM favorites WHERE user_id={uid}")
            == "10068"
        )
    finally:
        query(mysql, "UPDATE news SET status=1 WHERE id=10067")
    assert client.delete(FAVORITES + "/999999", headers=first).status_code == 200


def test_cancel_rollback_and_concurrency(services):
    client, mysql = services
    asyncio.run(seed(client.app.state.test_settings, notices=False))
    uid, headers = view_reader(client, "remove_parallel")
    path = FAVORITES + "/10069"
    assert client.put(path, headers=headers).status_code == 201
    sql = f"SELECT COUNT(*) FROM favorites WHERE user_id={uid} AND news_id=10069"

    @asynccontextmanager
    async def fail_before_commit(session):
        async with transaction(session):
            yield
            raise OSError("模拟取消收藏提交失败")

    with patch("app.services.favorites.transaction", fail_before_commit):
        assert client.delete(path, headers=headers).status_code == 503
    assert query(mysql, sql) == "1"
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(
            pool.map(lambda _: client.delete(path, headers=headers), range(4))
        )
    assert all(
        r.status_code == 200 and r.json()["data"]["is_favorited"] is False
        for r in results
    )
    assert query(mysql, sql) == "0"


def test_favorite_list(services):
    client, mysql = services
    asyncio.run(seed(client.app.state.test_settings, notices=False))
    uid, first = view_reader(client, "list_first")
    _, second = view_reader(client, "list_second")
    assert client.get(FAVORITES).status_code == 401
    assert client.get(FAVORITES, headers=first).json()["data"] == {
        "items": [],
        "page_size": 10,
        "has_more": False,
        "next_cursor": None,
    }
    for size in (0, 51):
        assert (
            client.get(FAVORITES, headers=first, params={"page_size": size}).status_code
            == 422
        )

    # 最新插入的一条刻意设为最早收藏，另两条同秒收藏。
    for news_id, day in [(10151, 2), (10152, 2), (10153, 1)]:
        query(
            mysql,
            f"INSERT INTO favorites (user_id,news_id,created_at) VALUES ({uid},{news_id},'2026-01-0{day}')",
        )
    assert client.put(FAVORITES + "/10154", headers=second).status_code == 201

    query(mysql, "UPDATE news SET status=0 WHERE id=10152")
    query(mysql, "UPDATE categories SET is_enabled=0 WHERE id=104")
    try:
        response = client.get(FAVORITES, headers=first, params={"page_size": 1})
        assert response.headers["cache-control"] == "private, no-store"
        page = response.json()["data"]
        assert page["has_more"] and page["page_size"] == 1
        (unavailable,) = page["items"]
        assert unavailable == {
            "id": query(
                mysql, f"SELECT id FROM favorites WHERE user_id={uid} AND news_id=10152"
            ).strip(),
            "news_id": "10152",
            "favorited_at": "2026-01-02T00:00:00Z",
            "is_available": False,
            "news": None,
        }
        cursor = page["next_cursor"]
        for auth, token in [(first, "!!!"), (first, ""), (second, cursor)]:
            invalid = client.get(FAVORITES, headers=auth, params={"cursor": token})
            assert invalid.status_code == 400 and invalid.json()["code"] == 40005
        last = client.get(
            FAVORITES, headers=first, params={"cursor": cursor, "page_size": 2}
        ).json()["data"]
        assert not last["has_more"] and last["next_cursor"] is None
        assert [x["news_id"] for x in last["items"]] == ["10151", "10153"]
        for item in last["items"]:
            assert item["is_available"] and item["news"]["id"] == item["news_id"]
            assert item["news"]["category_id"] == 104 and "content" not in item["news"]
        other = client.get(FAVORITES, headers=second, params={"user_id": uid}).json()[
            "data"
        ]
        assert [x["news_id"] for x in other["items"]] == ["10154"]
        assert client.delete(FAVORITES + "/10152", headers=first).status_code == 200
        assert (
            client.get(FAVORITES, headers=first).json()["data"]["items"]
            == last["items"]
        )
    finally:
        query(mysql, "UPDATE news SET status=1 WHERE id=10152")
        query(mysql, "UPDATE categories SET is_enabled=1 WHERE id=104")


def test_favorite_count(services):
    client, mysql = services
    asyncio.run(seed(client.app.state.test_settings, notices=False))
    uid, first = view_reader(client, "count_first")
    _, second = view_reader(client, "count_second")
    path = FAVORITES + "/count"
    article = FAVORITES + "/10155"
    assert client.get(path).status_code == 401

    def check(expected):
        response = client.get(path, headers=first)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "private, no-store"
        assert response.json() == {
            "code": 0,
            "message": "获取成功",
            "data": {"count": expected},
        }

    check(0)
    assert client.put(article, headers=first).status_code == 201
    check(1)
    assert client.put(article, headers=first).status_code == 200
    check(1)
    assert client.put(FAVORITES + "/10156", headers=first).status_code == 201
    check(2)
    other = client.get(path, headers=second, params={"user_id": uid})
    assert other.json()["data"] == {"count": 0}
    query(mysql, "UPDATE news SET status=0 WHERE id=10155")
    try:
        check(2)
        assert client.delete(article, headers=first).status_code == 200
        check(1)
        assert client.delete(article, headers=first).status_code == 200
        check(1)
    finally:
        query(mysql, "UPDATE news SET status=1 WHERE id=10155")
    with patch("app.repositories.favorites.count_favorites", side_effect=OSError):
        assert client.get(path, headers=first).status_code == 503


HISTORY = "/api/v1/users/me/history"


def test_history_list(services):
    client, mysql = services
    asyncio.run(seed(client.app.state.test_settings, notices=False))
    uid, first = view_reader(client, "history_first")
    _, second = view_reader(client, "history_second")
    assert client.get(HISTORY).status_code == 401
    assert client.get(HISTORY, headers=first).json()["data"] == {
        "items": [],
        "page_size": 10,
        "has_more": False,
        "next_cursor": None,
    }
    for size in (0, 51):
        assert (
            client.get(HISTORY, headers=first, params={"page_size": size}).status_code
            == 422
        )
    detail = PATH + "/10161"
    before = client.get(detail).json()["data"]["view_count"]
    for auth in (first, second, first):
        assert client.post(detail + "/views", headers=auth).status_code == 200
    query(mysql, f"UPDATE user_settings SET history_enabled=0 WHERE user_id={uid}")
    response = client.get(HISTORY, headers=first)
    assert response.headers["cache-control"] == "private, no-store"
    (item,) = response.json()["data"]["items"]
    assert item["news_id"] == "10161" and item["view_count"] == 2
    assert item["news"]["view_count"] == before + 3
    assert item["first_viewed_at"] < item["last_viewed_at"]
    assert "content" not in item["news"]
    (other,) = client.get(HISTORY, headers=second, params={"user_id": uid}).json()[
        "data"
    ]["items"]
    assert other["view_count"] == 1 and other["id"] != item["id"]
    with patch("app.repositories.history.list_history", side_effect=OSError):
        assert client.get(HISTORY, headers=first).status_code == 503


def test_history_cursor_and_visibility(services):
    client, mysql = services
    asyncio.run(seed(client.app.state.test_settings, notices=False))
    uid, first = view_reader(client, "history_pages")
    _, second = view_reader(client, "history_other")
    for news_id, micros in [(10162, 123457), (10163, 123457), (10164, 123456)]:
        query(
            mysql,
            f"""INSERT INTO browsing_history (user_id,news_id,created_at,last_viewed_at)
        VALUES ({uid},{news_id},'2026-01-01','2026-01-02 00:00:00.{micros}')""",
        )
    query(mysql, "UPDATE news SET status=0 WHERE id=10163")
    query(mysql, "UPDATE categories SET is_enabled=0 WHERE id=104")
    try:
        params = {"page_size": 1}
        for expected in ("10163", "10162", "10164"):
            page = client.get(HISTORY, headers=first, params=params).json()["data"]
            (item,) = page["items"]
            assert item["news_id"] == expected
            if expected == "10163":
                assert not item["is_available"] and item["news"] is None
                assert item["last_viewed_at"] == "2026-01-02T00:00:00.123457Z"
                for auth, token in [
                    (second, page["next_cursor"]),
                    (first, "!!!"),
                    (first, ""),
                ]:
                    invalid = client.get(
                        HISTORY, headers=auth, params={"cursor": token}
                    )
                    assert (
                        invalid.status_code == 400 and invalid.json()["code"] == 40005
                    )
            else:
                assert item["is_available"] and item["news"]["id"] == expected
            if expected == "10164":
                assert not page["has_more"] and page["next_cursor"] is None
            else:
                assert page["has_more"] and page["next_cursor"]
                params["cursor"] = page["next_cursor"]
    finally:
        query(mysql, "UPDATE news SET status=1 WHERE id=10163")
        query(mysql, "UPDATE categories SET is_enabled=1 WHERE id=104")


def test_delete_history_item(services):
    client, mysql = services
    asyncio.run(seed(client.app.state.test_settings, notices=False))
    uid, first = view_reader(client, "hist_delete")
    _, second = view_reader(client, "hist_keep")
    path = HISTORY + "/10165"
    detail = PATH + "/10165"
    assert client.delete(path).status_code == 401
    assert client.delete(HISTORY + "/0", headers=first).status_code == 422
    assert client.put(FAVORITES + "/10165", headers=first).status_code == 201
    for auth in (first, first, second):
        assert client.post(detail + "/views", headers=auth).status_code == 200
    assert client.post(PATH + "/10166/views", headers=first).status_code == 200
    before = client.get(detail, headers=first).json()["data"]
    for _ in range(2):
        response = client.delete(path, headers=first)
        assert response.status_code == 200
        assert response.json() == {"code": 0, "message": "删除成功", "data": None}
    (remaining,) = client.get(HISTORY, headers=first).json()["data"]["items"]
    assert remaining["news_id"] == "10166"
    (other,) = client.get(HISTORY, headers=second).json()["data"]["items"]
    assert other["news_id"] == "10165" and other["view_count"] == 1
    after = client.get(detail, headers=first).json()["data"]
    assert after["is_favorited"] and after["view_count"] == before["view_count"]
    assert client.post(detail + "/views", headers=first).status_code == 200
    latest = client.get(HISTORY, headers=first).json()["data"]["items"][0]
    assert latest["news_id"] == "10165" and latest["view_count"] == 1
    assert latest["first_viewed_at"] == latest["last_viewed_at"]
    query(mysql, f"UPDATE user_settings SET history_enabled=0 WHERE user_id={uid}")
    query(mysql, "UPDATE news SET status=0 WHERE id=10165")
    try:
        assert client.delete(path, headers=first).status_code == 200
        assert client.get(HISTORY, headers=first).json()["data"]["items"] == [remaining]
    finally:
        query(mysql, "UPDATE news SET status=1 WHERE id=10165")


def test_clear_history(services):
    from app.repositories import history

    client, mysql = services
    asyncio.run(seed(client.app.state.test_settings, notices=False))
    uid, first = view_reader(client, "hist_clear")
    _, second = view_reader(client, "hist_other")
    detail = PATH + "/10167"
    assert client.delete(HISTORY).status_code == 401
    assert client.put(FAVORITES + "/10167", headers=first).status_code == 201
    for auth in (first, second):
        assert client.post(detail + "/views", headers=auth).status_code == 200
    assert client.post(PATH + "/10168/views", headers=first).status_code == 200
    before = client.get(detail, headers=first).json()["data"]
    query(mysql, f"UPDATE user_settings SET history_enabled=0 WHERE user_id={uid}")

    original = history.clear_history

    async def fail_after_delete(session, user_id):
        await original(session, user_id)
        raise OSError

    with patch.object(history, "clear_history", fail_after_delete):
        assert client.delete(HISTORY, headers=first).status_code == 503
    assert len(client.get(HISTORY, headers=first).json()["data"]["items"]) == 2
    for _ in range(2):
        response = client.delete(HISTORY, headers=first)
        assert response.status_code == 200
        assert response.json() == {"code": 0, "message": "清空成功", "data": None}
        assert client.get(HISTORY, headers=first).json()["data"]["items"] == []
    (other,) = client.get(HISTORY, headers=second).json()["data"]["items"]
    assert other["news_id"] == "10167"
    after = client.get(detail, headers=first).json()["data"]
    assert after["is_favorited"] and after["view_count"] == before["view_count"]
    assert client.post(detail + "/views", headers=first).status_code == 200
    assert client.get(HISTORY, headers=first).json()["data"]["items"] == []
    query(mysql, f"UPDATE user_settings SET history_enabled=1 WHERE user_id={uid}")
    assert client.post(detail + "/views", headers=first).status_code == 200
    with ThreadPoolExecutor(max_workers=2) as pool:
        clear = pool.submit(client.delete, HISTORY, headers=first)
        report = pool.submit(client.post, detail + "/views", headers=first)
        assert clear.result().status_code == report.result().status_code == 200
    items = client.get(HISTORY, headers=first).json()["data"]["items"]
    assert [i["view_count"] for i in items] in ([], [1])
    assert client.get(detail).json()["data"]["view_count"] == before["view_count"] + 3
