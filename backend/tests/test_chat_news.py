"""离线验证短期记忆和按序号引用新闻。"""

import asyncio
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest

from scripts.chat_news import MAX_TURNS, Memory, RunState, chat, session_key
from tests.test_tool_news import reply


def ranked():
    memory = Memory()
    state = RunState(set(), observed_ids={3, 8}, list_ids={3, 8})
    memory.append("科技热榜", "1. ID: 8\n2. ID：3", state)
    return memory


def test_whole_turn_window():
    memory = ranked()
    assert memory.latest_list() == [8, 3]
    assert memory.new_state("详情").known_ids == {3, 8}
    for i in range(MAX_TURNS):
        memory.append(str(i), "ID 777", RunState(set()))
    assert len(memory.messages()) == MAX_TURNS * 2
    assert memory.messages()[0] == {"role": "user", "content": "0"}
    assert not memory.latest_list()
    assert not memory.new_state("继续").known_ids


@pytest.mark.parametrize("text", ["ID 4", "ID 9、ID 4", "ID 4、ID 4"])
def test_ambiguous_list_supersedes_old_one(text):
    memory = ranked()
    memory.append("新榜", text, RunState(set(), observed_ids={4, 5}, list_ids={4, 5}))
    assert memory.latest_list() == []


def test_follow_up_fetches_verified_article():
    redis = AsyncMock()
    redis.get.return_value = ranked().model_dump_json()
    redis.eval.return_value = 1
    sid = uuid4()
    with (
        patch(
            "scripts.chat_news.get_news_detail",
            return_value=[{"id": 3, "title": "示例", "content": "完整正文"}],
        ) as detail,
        patch("scripts.chat_news.ask_news", return_value=reply(finish="stop")) as ask,
    ):
        text = asyncio.run(chat(redis, "unused", sid, "详细介绍第二条"))
    assert detail.await_args.args[0].news_id == 3
    assert "第二条" not in ask.await_args.args[1]
    assert "完整正文" in ask.await_args.kwargs["news"]
    assert "示例" in text
    assert redis.eval.await_args.args[2] == session_key(sid)
    stored = Memory.model_validate_json(redis.eval.await_args.args[4])
    assert stored.turns[-1].question == "详细介绍第二条"
    assert "完整正文" not in stored.model_dump_json()
    assert stored.latest_list() == [8, 3]


def test_no_context_no_lookup():
    redis = AsyncMock()
    redis.get.return_value = None
    with patch("scripts.chat_news.get_news_detail") as detail:
        assert "提供新闻 ID" in asyncio.run(chat(redis, "unused", uuid4(), "第2条"))
    detail.assert_not_awaited()


def test_stale_history_rejected():
    redis = AsyncMock()
    redis.get.return_value = ranked().model_dump_json()
    redis.eval.return_value = 0
    with (
        patch("scripts.chat_news.answer", return_value="回答") as agent,
        pytest.raises(ValueError, match="会话已更新"),
    ):
        asyncio.run(chat(redis, "unused", uuid4(), "继续"))
    assert agent.await_args.kwargs["history"] == ranked().messages()


def test_failed_answer_not_saved():
    redis = AsyncMock()
    redis.get.return_value = None
    with (
        patch("scripts.chat_news.answer", side_effect=ValueError("失败")),
        pytest.raises(ValueError, match="失败"),
    ):
        asyncio.run(chat(redis, "unused", uuid4(), "你好"))
    redis.eval.assert_not_awaited()
