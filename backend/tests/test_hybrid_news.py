import asyncio
from types import SimpleNamespace

import pytest

from app.ai.ranking import terms
from scripts import hybrid_news as demo


def test_terms():
    assert terms("旧手机 AI 144条") == ["旧手", "手机", "ai", "144", "条"]


def test_bm25():
    assert demo.bm25("手机 144", {1: "手机", 2: "手机 144", 3: "相机"}) == [2, 1]
    assert demo.bm25("手机", {1: "", 2: "相机"}) == []
    assert demo.bm25("手机", {}) == []


def test_fuse_counts_each_list_once():
    assert list(demo.fuse([1, 1, 2], [2, 3])) == [2, 1, 3]
    assert demo.fuse([1, 1], []) == {1: 1 / 61}


def test_numbers_keep_ties_and_ignore_image_paths():
    rows = [
        {"id": 1, "title": "1440", "content": "![配图](/144.svg)"},
        {"id": 2, "title": "报道", "content": "144条"},
        {"id": 3, "title": "报道", "content": "144条"},
    ]
    assert demo.numeric_order("144条建议", rows) == [2, 3, 1]
    assert demo.numeric_order("建议", rows) == [1, 2, 3]


@pytest.mark.parametrize(
    "raw",
    ['{"order":[1,1]}', '{"order":[1]}', '{"order":[true,2]}', '{"order":[1,3]}', "[]"],
)
def test_reject_invalid_order(raw):
    with pytest.raises(ValueError):
        demo.validate_order(raw, [1, 2])


def test_model_order(monkeypatch):
    async def fake(key, question, **kwargs):
        message = SimpleNamespace(content='{"order":[2,1]}')
        return SimpleNamespace(
            choices=[SimpleNamespace(finish_reason="stop", message=message)]
        )

    monkeypatch.setattr(demo, "ask_news", fake)
    assert asyncio.run(demo.model_order("test", "报道", [{"id": 1}, {"id": 2}])) == [
        2,
        1,
    ]
