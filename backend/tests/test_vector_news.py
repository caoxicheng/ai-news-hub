"""用内存 HTTP 传输验证第十二课，测试不需要启动 Qdrant。"""

import json
from unittest.mock import patch

import httpx
import pytest

from scripts import vector_news as db
from scripts.embed_news import ollama_batch

ROW = {
    "id": 10023,
    "category_id": 101,
    "title": "旧手机",
    "content": "导语。\n\n其他段落",
}


def ok(result):
    return httpx.Response(200, json={"status": "ok", "result": result})


def info(size=1024):
    return ok({"config": {"params": {"vectors": {"size": size, "distance": "Cosine"}}}})


def test_document_batch_has_no_query_prefix():
    with patch("scripts.embed_news.httpx.post") as post:
        post.return_value.json.return_value = {"embeddings": [[1.0] * 1024]}
        ollama_batch([db.document(ROW)], first_is_query=False)
    assert post.call_args.kwargs["json"]["input"] == ["旧手机。导语。"]


def test_upsert_and_resume():
    points = {}
    created = False

    def handle(request):
        nonlocal created
        if request.method == "GET":
            return info() if created else httpx.Response(404)
        data = json.loads(request.content)
        if request.url.path == db.PATH:
            assert data == {"vectors": db.VECTOR}
            created = True
            return ok(True)
        if request.method == "POST":
            return ok([points[i] for i in data["ids"] if i in points])
        assert request.url.params["wait"] == "true"
        for p in data["points"]:
            points[p["id"]] = p
        return ok({"status": "completed"})

    with (
        httpx.Client(base_url=db.URL, transport=httpx.MockTransport(handle)) as client,
        patch("scripts.vector_news.ollama_batch") as encode,
    ):
        encode.return_value.vectors = [[0.5] * 1024]
        assert db.index(client, [ROW]) == 1
        assert db.index(client, [ROW]) == 0
        encode.assert_called_once_with([db.document(ROW)], first_is_query=False)
        assert db.index(client, [ROW | {"title": "标题更新"}]) == 1
        assert list(points) == [10023]
        assert points[10023]["payload"] != db.metadata(ROW)


def test_wrong_collection_is_not_overwritten():
    with (
        httpx.Client(
            base_url=db.URL, transport=httpx.MockTransport(lambda req: info(512))
        ) as client,
        pytest.raises(ValueError, match="维度"),
    ):
        db.index(client, [ROW])


def test_filter_stale_and_refill_in_rank_order():
    def handle(request):
        if request.method == "GET":
            return info()
        data = json.loads(request.content)
        assert data["filter"]["must"][0]["match"]["value"] == 101
        ids = range(1, 21) if data["offset"] == 0 else [22, 21]
        return ok(
            {
                "points": [
                    {"id": i, "score": 1 - i / 100, "payload": db.metadata(ROW)}
                    for i in ids
                ]
            }
        )

    with (
        httpx.Client(base_url=db.URL, transport=httpx.MockTransport(handle)) as client,
        patch("scripts.vector_news.ollama_batch") as encode,
        patch("scripts.vector_news.articles") as articles,
    ):
        encode.return_value.vectors = [[1.0] * 1024]
        articles.side_effect = [
            [ROW | {"id": 1, "title": "已修改"}],
            [ROW | {"id": 21}, ROW | {"id": 22}],
        ]
        hits = db.search(client, "观鸟", 2, 101)
        assert [h[1] for h in hits] == [22, 21]
        encode.assert_called_once_with(["观鸟"])
