"""用离线模型响应检查工具调用边界和消息顺序。"""

import asyncio
import json
from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

import pytest
from openai.types.chat import ChatCompletion

from scripts.tool_news import HotNewsArgs, answer, hot_query

ARGS = {"category": "科技", "period": "all", "limit": 3}


def call(name="get_hot_news", arguments=None):
    if arguments is None:
        arguments = json.dumps(ARGS)
    return {
        "id": "call_01",
        "type": "function",
        "function": {"name": name, "arguments": arguments},
    }


def reply(*calls, finish="tool_calls"):
    return ChatCompletion.model_validate(
        {
            "id": "demo",
            "model": "local",
            "object": "chat.completion",
            "created": 0,
            "choices": [
                {
                    "index": 0,
                    "finish_reason": finish,
                    "message": {
                        "role": "assistant",
                        "tool_calls": list(calls),
                        "content": None if calls else "回答",
                    },
                }
            ],
        }
    )


@pytest.fixture
def tools():
    with (
        patch("scripts.tool_news.local_client") as client,
        patch("scripts.tool_news.get_hot_news") as query,
    ):
        create = AsyncMock()
        client.return_value.__aenter__.return_value.chat.completions.create = create
        yield create, query


def test_round_trip(tools):
    create, query = tools
    create.side_effect = [reply(call()), reply(finish="stop")]
    query.return_value = [{"title": "标题", "view_count": 123}]
    assert asyncio.run(answer("unused", "科技热榜")) == "回答"
    query.assert_awaited_once_with(HotNewsArgs(**ARGS))
    first, second = create.await_args_list
    assert first.kwargs["tool_choice"] == "auto"
    assert "tools" not in second.kwargs
    messages = second.kwargs["messages"]
    assert [m["role"] for m in messages] == ["system", "user", "assistant", "tool"]
    assert messages[-1]["tool_call_id"] == messages[-2]["tool_calls"][0]["id"]
    assert json.loads(messages[-1]["content"]) == {
        "query": ARGS,
        "items": query.return_value,
    }


@pytest.mark.parametrize(
    "response",
    [
        reply(call("other")),
        reply(call(arguments="{")),
        reply(call(), call()),
        reply(call(), finish="length"),
        *(
            reply(call(arguments=json.dumps(ARGS | change)))
            for change in [
                {"category": "未知"},
                {"period": "week"},
                {"limit": 0},
                {"limit": 6},
                {"limit": "3"},
                {"sql": "test"},
            ]
        ),
    ],
)
def test_invalid_call_never_queries(tools, response):
    create, query = tools
    create.return_value = response
    with pytest.raises(ValueError):
        asyncio.run(answer("unused", "热门新闻"))
    query.assert_not_awaited()


def test_direct_reply(tools):
    create, query = tools
    create.return_value = reply(finish="stop")
    assert asyncio.run(answer("unused", "你好")) == "回答"
    query.assert_not_awaited()


def test_no_matches(tools):
    create, query = tools
    create.return_value = reply(call())
    query.return_value = []
    assert "没有" in asyncio.run(answer("unused", "热门新闻"))
    create.assert_awaited_once()


def test_shanghai_today_across_utc_midnight():
    args = HotNewsArgs(category="科技", period="today", limit=3)
    statement = hot_query(args, datetime(2026, 12, 17, 17, tzinfo=UTC))
    params = statement.compile().params.values()
    assert datetime(2026, 12, 17, 16) in params
    assert datetime(2026, 12, 18, 16) in params
