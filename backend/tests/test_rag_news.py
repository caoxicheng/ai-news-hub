"""离线验证检索增强生成的引用和拒答边界。"""

import asyncio
import json
from unittest.mock import patch

import pytest

from scripts.rag_news import INSUFFICIENT, Answer, build_context, generate, render
from tests.test_tool_news import reply

HITS = [
    (
        0.8,
        {
            "id": 20,
            "title": "云湾首日",
            "content": "首日共有70人到访。\n\n现场有人答疑。",
        },
    ),
    (0.6, {"id": 12, "title": "松屿回访", "content": "共收到159份反馈。"}),
]
POINT = {"source": 1, "text": "云湾有70人到访。", "quotes": ["首日共有70人到访。"]}


def test_render_uses_only_verified_sources():
    sources = build_context(HITS)
    point = {"source": 2, "text": "收到159份反馈。", "quotes": ["共收到159份反馈。"]}
    answer = Answer(
        points=[
            point,
            POINT,
            POINT | {"text": "现场答疑", "quotes": ["现场有人答疑。"]},
        ]
    )
    text = render(answer, sources)
    assert "[1] 松屿回访  /news/12" in text
    assert text.count("/news/20") == 1
    assert text.count("[2]") == 3
    assert "/news/20" not in render(Answer(points=[point]), sources)


@pytest.mark.parametrize(
    "change",
    [
        {"source": 0},
        {"source": 3},
        {"source": 2},
        {"quotes": ["新闻没有这句话"]},
        {"text": "7人到访"},
        {"quotes": ["现场有人答疑。"]},
        {"quotes": []},
        {"url": "自造来源"},
    ],
)
def test_reject_bad_citations(change):
    with pytest.raises(ValueError):
        render(Answer(points=[POINT | change]), build_context(HITS))


def test_no_hits_skips_model():
    with patch("scripts.rag_news.ask_news") as ask:
        assert asyncio.run(generate("unused", "问题", [])) == INSUFFICIENT
        ask.assert_not_awaited()


def test_related_articles_without_answer():
    response = reply(finish="stop")
    response.choices[0].message.content = '{"points":[]}'
    with patch("scripts.rag_news.ask_news", return_value=response) as ask:
        assert (
            asyncio.run(generate("unused", "单价多少", build_context(HITS)))
            == INSUFFICIENT
        )
    assert (
        json.loads(ask.await_args.kwargs["news"])[0]["content"] == HITS[0][1]["content"]
    )


def test_truncated_json_rejected():
    response = reply(finish="length")
    response.choices[0].message.content = '{"points":[]}'
    with (
        patch("scripts.rag_news.ask_news", return_value=response),
        pytest.raises(ValueError, match="未正常完成"),
    ):
        asyncio.run(generate("unused", "问题", build_context(HITS)))
