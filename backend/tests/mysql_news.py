"""单独运行时复用临时 MySQL、Redis 容器，不修改开发库。"""

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from itertools import pairwise
from unittest.mock import patch

from mysql_registration import PASSWORD, login, query
from mysql_registration import services as services  # noqa: PLC0414 - 注册共享 pytest fixture
from redis.exceptions import ConnectionError

from scripts.seed_news import seed

PATH = "/api/v1/news"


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

    def reader(name):
        response = client.post(
            "/api/v1/auth/register", json={"username": name, "password": PASSWORD}
        )
        assert response.status_code == 201
        data = login(client, name).json()["data"]
        return int(data["user"]["id"]), {
            "Authorization": "Bearer " + data["access_token"]
        }

    uid, first = reader("detail_first")
    _, second = reader("detail_second")
    query(mysql, f"INSERT INTO favorites(user_id,news_id) VALUES ({uid},10052)")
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
