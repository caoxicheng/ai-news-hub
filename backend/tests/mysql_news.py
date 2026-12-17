"""单独运行时复用临时 MySQL、Redis 容器，不修改开发库。"""

import asyncio
from itertools import pairwise
from unittest.mock import patch

from mysql_registration import query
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
