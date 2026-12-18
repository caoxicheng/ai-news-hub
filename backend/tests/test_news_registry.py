"""离线验证工具分发、ReAct 观察结果、调用预算与上下文。"""

import asyncio
import json
from unittest.mock import AsyncMock, patch

import pytest

from scripts.news_registry import MAX_CALLS, REGISTRY, answer
from tests.test_tool_news import call, reply


def search(cid="s", keyword="图书馆"):
    return call("search_news", json.dumps({"keyword": keyword, "limit": 1})) | {
        "id": cid
    }


@pytest.fixture
def tools():
    with (
        patch("scripts.news_registry.local_client") as client,
        patch("scripts.news_registry.fetch_rows") as query,
    ):
        create = AsyncMock()
        client.return_value.__aenter__.return_value.chat.completions.create = create
        query.return_value = []
        yield create, query


def test_batch_and_followup(tools):
    create, query = tools
    create.side_effect = [
        reply(search(), call()),
        reply(call("get_news_detail", '{"news_id":10002}') | {"id": "d"}),
        reply(finish="stop"),
    ]
    query.side_effect = [
        [{"id": 10002, "title": "图书馆"}],
        [],
        [{"id": 10002, "content": "正文"}],
    ]
    assert (
        asyncio.run(answer("unused", "搜索、查询热榜并阅读正文", trace=True)) == "回答"
    )
    first, second, third = create.await_args_list
    assert {t["function"]["name"] for t in first.kwargs["tools"]} == set(REGISTRY)
    messages = second.kwargs["messages"]
    assert [m["role"] for m in messages] == [
        "system",
        "user",
        "assistant",
        "tool",
        "tool",
    ]
    assert [m["tool_call_id"] for m in messages[-2:]] == ["s", "call_01"]
    assert json.loads(messages[-2]["content"])["items"][0]["id"] == 10002
    assert json.loads(messages[-1]["content"])["items"] == []
    final = third.kwargs["messages"][-1]
    assert final["tool_call_id"] == "d"
    assert json.loads(final["content"])["items"][0]["content"] == "正文"
    assert query.await_count == 3


@pytest.mark.parametrize(
    "bad",
    [
        search(),
        search("b", "  "),
        search("b", "字" * 51),
        call("unknown"),
        call("get_news_detail", '{"news_id":0}'),
        call("get_news_detail", '{"news_id":1,"sql":"x"}'),
    ],
)
def test_whole_batch_checked_before_execution(tools, bad):
    create, query = tools
    create.return_value = reply(search(), bad)
    with pytest.raises(ValueError):
        asyncio.run(answer("unused", "搜索"))
    query.assert_not_awaited()


def test_call_budget_across_rounds(tools):
    create, query = tools
    create.side_effect = [
        reply(search()),
        reply(*(search(str(i)) for i in range(MAX_CALLS))),
    ]
    with pytest.raises(ValueError, match="预算"):
        asyncio.run(answer("unused", "搜索"))
    query.assert_awaited_once()


def test_final_turn_disables_tools(tools):
    create, query = tools
    create.side_effect = [
        reply(search(keyword=word)) for word in ("甲", "乙", "丙", "丁")
    ]
    with pytest.raises(ValueError, match="预算"):
        asyncio.run(answer("unused", "重复查询"))
    assert query.await_count == 3
    assert "tools" not in create.await_args.kwargs


def detail():
    return call("get_news_detail", '{"news_id":10002}') | {"id": "d"}


def test_empty_observation_then_fallback(tools):
    create, query = tools
    create.side_effect = [
        reply(search(keyword="月球图书馆")),
        reply(search()),
        reply(detail()),
        reply(finish="stop"),
    ]
    query.side_effect = [[], [{"id": 10002}], [{"id": 10002, "content": "来自正文"}]]
    assert (
        asyncio.run(answer("unused", "先查月球图书馆，未命中再搜图书馆并读正文"))
        == "回答"
    )
    _, second, third, last = create.await_args_list
    assert json.loads(second.kwargs["messages"][-1]["content"])["items"] == []
    assert json.loads(third.kwargs["messages"][-1]["content"])["items"] == [
        {"id": 10002}
    ]
    assert "tools" not in last.kwargs
    assert any("来自正文" in m.get("content", "") for m in last.kwargs["messages"])
    assert query.await_count == 3


def test_repeated_query_becomes_feedback(tools):
    create, query = tools
    create.side_effect = [
        reply(search()),
        reply(search("different", " 图书馆 ")),
        reply(finish="stop"),
    ]
    asyncio.run(answer("unused", "查图书馆"))
    query.assert_awaited_once()
    result = create.await_args.kwargs["messages"][-1]
    assert result["tool_call_id"] == "different"
    assert "相同查询" in json.loads(result["content"])["error"]


def test_unobserved_id_can_be_corrected(tools):
    create, query = tools
    create.side_effect = [
        reply(detail()),
        reply(search()),
        reply(detail()),
        reply(finish="stop"),
    ]
    query.side_effect = [[{"id": 10002}], [{"id": 10002, "content": "正文"}]]
    asyncio.run(answer("unused", "10002 条记录中查图书馆"))
    feedback = create.await_args_list[1].kwargs["messages"][-1]
    assert "来源" in json.loads(feedback["content"])["error"]
    assert query.await_count == 2


def test_same_batch_cannot_guess_id(tools):
    create, query = tools
    create.side_effect = [reply(search(), detail()), reply(finish="stop")]
    query.return_value = [{"id": 10002}]
    asyncio.run(answer("unused", "先搜索再看详情"))
    query.assert_awaited_once()
    assert "error" in json.loads(create.await_args.kwargs["messages"][-1]["content"])


def test_explicit_id_is_scoped_to_one_question(tools):
    create, query = tools
    create.side_effect = [
        reply(detail()),
        reply(finish="stop"),
        reply(detail()),
        reply(finish="stop"),
    ]
    asyncio.run(answer("unused", "查看 ID 为 10002 的新闻"))
    asyncio.run(answer("unused", "查看新闻"))
    query.assert_awaited_once()


def test_direct_reply(tools):
    create, query = tools
    create.return_value = reply(finish="stop")
    assert asyncio.run(answer("unused", "你好")) == "回答"
    query.assert_not_awaited()
