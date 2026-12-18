"""离线验证编码批次和检索顺序，不依赖本地模型权重。"""

import math
from unittest.mock import patch

import pytest

from scripts.embed_news import Batch, embed, rank, unit


def test_rank_normalizes_and_preserves_document_indexes():
    rows = [[2, 0], [0, 8], [1, 0], [-1, 0], [4, 0]]
    assert rank(rows) == [(1, 1), (3, 1), (0, 0), (2, -1)]


def test_normalization():
    assert math.hypot(*unit([3, 4])) == pytest.approx(1)
    with pytest.raises(ValueError, match="零向量"):
        unit([0, 0])


@pytest.mark.parametrize("texts", [[], [""], ["问题", "  "]])
def test_empty_text(texts):
    with pytest.raises(ValueError, match="非空"):
        embed(texts)


@pytest.mark.parametrize("vectors", [[], [[1.0]], [[1.0] * 512, [0.0] * 512]])
def test_wrong_shape(vectors):
    with (
        patch("scripts.bge_local.encode", return_value=vectors),
        pytest.raises(ValueError, match="维度"),
    ):
        embed(["问题"])


def test_reject_non_finite_values():
    with pytest.raises(ValueError):
        Batch(revision=1, dimension=1, vectors=[[math.nan]])


def test_bge_checksum(tmp_path):
    (tmp_path / "tokenizer.json").write_bytes(b"invalid")
    from scripts import bge_local

    with (
        patch.object(bge_local, "CACHE", tmp_path),
        pytest.raises(ValueError, match="校验失败"),
    ):
        bge_local.read_asset("tokenizer.json", download=False)


def test_ollama_query_and_documents():
    with patch("scripts.embed_news.httpx.post") as post:
        post.return_value.json.return_value = {
            "embeddings": [[1.0] * 1024, [2.0] * 1024]
        }
        batch = embed(["问题", "文档"], "ollama")
    payload = post.call_args.kwargs["json"]
    assert payload["input"][0].endswith("Query: 问题")
    assert payload["input"][1] == "文档"
    assert payload["truncate"] is False
    assert batch.dimension == 1024


def test_ollama_missing_embeddings():
    with patch("scripts.embed_news.httpx.post") as post:
        post.return_value.json.return_value = {"embeddings": []}
        with pytest.raises(ValueError, match="未返回"):
            embed(["问题"], "ollama")
