"""离线验证新闻分析的校验和重试边界。"""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest
from openai import APIStatusError, APITimeoutError

from scripts.analyze_news import analyze, parse_analysis, response_format
from scripts.ask_news import NEWS
from scripts.news_topics import TOPICS

VALID = {
    "summary": "云湾市图书馆周五起开放至晚上十点，新增三十个自习座位。",
    "keywords": ["云湾市图书馆", "晚上十点", "自习座位"],
    "category": "社会",
    "evidence": NEWS,
}


def test_analysis_from_json():
    result = parse_analysis(json.dumps(VALID), NEWS)
    assert result.model_dump() == VALID


def test_output_formats():
    assert response_format("prompt") is None
    assert response_format("json_object") == {"type": "json_object"}
    fmt = response_format("json_schema")
    assert fmt["type"] == "json_schema"
    assert fmt["json_schema"]["strict"] is True
    schema = fmt["json_schema"]["schema"]
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == set(VALID)
    fields = schema["properties"]
    assert fields["category"]["enum"] == list(TOPICS)
    assert fields["summary"]["maxLength"] == 60
    keywords = fields["keywords"]
    assert keywords["minItems"] == keywords["maxItems"] == 3
    assert keywords["uniqueItems"] is True


def test_schema_still_requires_original_evidence():
    content = json.dumps(VALID | {"evidence": "该馆免费开放。"})
    choice = SimpleNamespace(
        finish_reason="stop", message=SimpleNamespace(content=content)
    )
    with (
        patch(
            "scripts.analyze_news.ask_news",
            return_value=SimpleNamespace(choices=[choice]),
        ) as ask,
        pytest.raises(ValueError, match="原文"),
    ):
        asyncio.run(analyze("unused", NEWS, False, 384, "json_schema"))
    assert ask.await_args.kwargs["response_format"] == response_format("json_schema")


@pytest.mark.parametrize(
    "change",
    [
        {"category": "本地民生"},
        {"summary": "字" * 61},
        {"keywords": "图书馆、周五、座位"},
        {"keywords": ["图书馆", "图书馆", "周五"]},
        {"keywords": ["图书馆", "周五", "门票"]},
        {"keywords": ["图书馆", "周五"]},
        {"evidence": "该馆免费开放。"},
        {"price": 0},
    ],
)
def test_invalid_analysis(change):
    with pytest.raises(ValueError):
        parse_analysis(json.dumps(VALID | change), NEWS)


def test_reject_truncated_even_when_text_is_valid_json():
    choice = SimpleNamespace(
        finish_reason="length", message=SimpleNamespace(content=json.dumps(VALID))
    )
    with (
        patch(
            "scripts.analyze_news.ask_news",
            return_value=SimpleNamespace(choices=[choice]),
        ),
        pytest.raises(ValueError, match="length"),
    ):
        asyncio.run(analyze("unused", NEWS, False, 8))


def answer(content=None, finish="stop"):
    if content is None:
        content = json.dumps(VALID)
    choice = SimpleNamespace(
        finish_reason=finish, message=SimpleNamespace(content=content)
    )
    return SimpleNamespace(choices=[choice])


def status(code, headers=None, body=None, message="error"):
    request = httpx.Request("POST", "http://localhost/")
    response = httpx.Response(code, request=request, headers=headers)
    return APIStatusError(message, response=response, body=body)


@pytest.mark.parametrize(
    "failure",
    [
        answer(finish="length"),
        status(
            502,
            body={"code": "structured_output_failed"},
            message="finish_reason=length",
        ),
    ],
)
def test_truncated_budget(failure):
    with patch("scripts.analyze_news.ask_news", side_effect=[failure, answer()]) as ask:
        result = asyncio.run(
            analyze("unused", NEWS, False, 8, "json_schema", attempts=3)
        )
    assert result.model_dump() == VALID
    assert [call.kwargs["max_tokens"] for call in ask.await_args_list] == [8, 384]


@pytest.mark.parametrize(
    ("bad", "hint"),
    [
        ("invalid private-text", "JSON"),
        (json.dumps(VALID | {"category": "private-text"}), "category"),
        (json.dumps(VALID | {"evidence": "private-text"}), "逐字摘录"),
    ],
)
def test_feedback(bad, hint):
    with patch(
        "scripts.analyze_news.ask_news", side_effect=[answer(bad), answer()]
    ) as ask:
        asyncio.run(analyze("unused", NEWS, False, 384, attempts=2))
    feedback = ask.await_args.kwargs["rules"].split("上次校验未通过。")[1]
    assert hint in feedback
    assert "private-text" not in feedback


def test_transient_backoff():
    timeout = APITimeoutError(request=httpx.Request("POST", "http://localhost/"))
    with (
        patch(
            "scripts.analyze_news.ask_news",
            side_effect=[timeout, status(503), answer()],
        ),
        patch("scripts.analyze_news.asyncio.sleep") as sleep,
    ):
        asyncio.run(analyze("unused", NEWS, False, 384, attempts=3))
    assert [call.args for call in sleep.await_args_list] == [(1,), (2,)]


def test_rate_limit_exhausted():
    with (
        patch(
            "scripts.analyze_news.ask_news",
            side_effect=status(429, {"retry-after": "4"}),
        ) as ask,
        patch("scripts.analyze_news.asyncio.sleep") as sleep,
        pytest.raises(APIStatusError),
    ):
        asyncio.run(analyze("unused", NEWS, False, 384, attempts=3))
    assert ask.await_count == 3
    assert [call.args for call in sleep.await_args_list] == [(4,), (4,)]


@pytest.mark.parametrize(
    "failure",
    [
        status(400),
        status(401),
        status(429, {"retry-after": "60"}),
        answer(finish="content_filter"),
        answer(finish="length"),
    ],
)
def test_stop_early(failure):
    with (
        patch("scripts.analyze_news.ask_news", side_effect=[failure]) as ask,
        pytest.raises((APIStatusError, ValueError)),
    ):
        asyncio.run(analyze("unused", NEWS, False, 1024, attempts=3))
    assert ask.await_count == 1
