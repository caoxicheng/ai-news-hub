"""用内存中的 SSE 响应测试真实 SDK 解码，无需启动模型。"""

import asyncio
import json
from contextlib import aclosing
from unittest.mock import patch

import httpx
import pytest
from openai import APIError, AsyncOpenAI

from scripts.stream_news import IncompleteAnswer, stream_news


def event(content=None, finish=None, **delta):
    choice = {
        "index": 0,
        "delta": {"content": content, **delta},
        "finish_reason": finish,
    }
    return {"choices": [choice]}


@pytest.fixture
def serve():
    def respond(*events):
        lines = [f"data: {json.dumps(e, ensure_ascii=False)}\n\n" for e in events]
        body = (": keep-alive\n\n" + "".join(lines) + "data: [DONE]\n\n").encode()

        def handle(request):
            assert json.loads(request.content)["stream"] is True
            return httpx.Response(
                200, headers={"content-type": "text/event-stream"}, content=body
            )

        return AsyncOpenAI(
            api_key="unused",
            base_url="http://localhost/v1",
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(handle)),
            max_retries=0,
        )

    with patch("scripts.stream_news.local_client") as local:

        def setup(*events):
            local.return_value = respond(*events)
            return local.return_value

        yield setup


async def collect(parts):
    async for text in stream_news("unused", "时间？"):
        parts.append(text)


def test_stream_text_and_stop(serve):
    client = serve(
        event(role="assistant"),
        {"choices": []},
        event("周五"),
        event(" "),
        event("十点", "stop"),
    )
    parts = []
    asyncio.run(collect(parts))
    assert parts == ["周五", " ", "十点"]
    assert client.is_closed()


@pytest.mark.parametrize(
    ("events", "match"),
    [
        ([event("半句", "length")], "截断"),
        ([event("半句")], "结束信号"),
        ([event(finish="stop")], "没有返回文字"),
        ([event(refusal="拒绝")], "拒绝"),
        ([event(finish="content_filter")], "异常结束"),
    ],
)
def test_incomplete(serve, events, match):
    client = serve(*events)
    with pytest.raises(IncompleteAnswer, match=match):
        asyncio.run(collect([]))
    assert client.is_closed()


def test_stream_error_after_first_text(serve):
    client = serve(
        event("半句"), {"error": {"message": "interrupted", "type": "server_error"}}
    )
    parts = []
    with pytest.raises(APIError):
        asyncio.run(collect(parts))
    assert parts == ["半句"]
    assert client.is_closed()


def test_consumer_stops_early(serve):
    client = serve(event("周五"), event("十点", "stop"))

    async def read_first():
        async with aclosing(stream_news("unused", "时间？")) as parts:
            assert await anext(parts) == "周五"
            assert not client.is_closed()
        assert client.is_closed()

    asyncio.run(read_first())
