"""第十四课：离线验证边界、覆盖范围、排序及原文定位。"""

from unittest.mock import patch

import pytest

from scripts.chunk_news import EVIDENCE, REPORT, merge, search, sources, split, variants
from scripts.rag_news import Answer, render


@pytest.mark.parametrize(("size", "overlap"), [(0, 0), (10, -1), (10, 10), (10, 11)])
def test_invalid_step(size, overlap):
    with pytest.raises(ValueError):
        split("正文", size, overlap)


def test_overlap_and_reversed_merge():
    text = "甲乙丙丁戊己庚辛"
    parts = split(text, 5, 2)
    assert [c.text for c in parts] == ["甲乙丙丁戊", "丁戊己庚辛"]
    assert merge(text, parts[::-1])[0].text == text
    assert split("   ", 2) == []


def test_paragraph_and_oversize_fallback():
    text = "首段\n\n第二段正文很长很长"
    chunks = split(text, 6, paragraphs=True)
    assert chunks[0].text == "首段\n\n"
    assert all(len(c.text) <= 6 and c.text == text[c.start : c.end] for c in chunks)
    assert "".join(c.text for c in chunks) == text


def test_separate_ranges_dont_invent_contiguous_quotes():
    text = "甲乙丙丁戊己"
    parts = split(text, 2)
    assert merge(text, [parts[2], parts[0]]) == [parts[0], parts[2]]


def test_fixture_evidence_and_location():
    text = REPORT.read_text(encoding="utf-8")
    groups = variants(text)
    assert EVIDENCE not in text[:1500]
    assert not any(EVIDENCE in c.text for c in groups["fixed"])
    for name in ["overlap", "paragraph"]:
        hit = next(c for c in groups[name] if EVIDENCE in c.text)
        context = sources(text, [hit])
        response = Answer(
            points=[{"source": 1, "text": "首批购入12台。", "quotes": [EVIDENCE]}]
        )
        output = render(response, context)
        assert f"第 {hit.start + 1} 至 {hit.end} 字符" in output
        assert "/news/" not in output


def test_rank_chunks_as_documents():
    chunks = split("甲乙丙丁", 2)
    with patch("scripts.chunk_news.ollama_batch") as encode:
        encode.return_value.vectors = [[0, 1], [1, 0]]
        assert search([1, 0], chunks, 1) == [(chunks[1], 1.0)]
        encode.assert_called_once_with(["甲乙", "丙丁"], first_is_query=False)
