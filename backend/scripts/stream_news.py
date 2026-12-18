"""第五课：从本机 Strata 流式读取新闻回答，测量首段文字和完整回答耗时。"""

import argparse
import asyncio
import sys
from collections.abc import AsyncIterator
from contextlib import aclosing
from time import perf_counter

import httpx
from openai import APIError, APIStatusError

from scripts.ask_news import MODEL, NEWS, RULES, local_client, news_messages, read_key


class IncompleteAnswer(Exception):
    """未收到完整、正常结束的文本回答。"""


async def stream_news(
    key: str, question: str, *, news: str = NEWS, max_tokens: int = 128
) -> AsyncIterator[str]:
    async with local_client(key) as client:
        stream = await client.chat.completions.create(
            model=MODEL,
            messages=news_messages(question, news, RULES),
            temperature=0.0,
            max_tokens=max_tokens,
            stream=True,
            extra_body={"reasoning_effort": "off"},
        )
        received_text = False
        async with stream:
            async for chunk in stream:
                if not chunk.choices:
                    continue
                choice = chunk.choices[0]
                if choice.delta.refusal:
                    raise IncompleteAnswer("模型拒绝回答")
                if text := choice.delta.content:
                    received_text = True
                    yield text
                # 结束信号可能和最后一段文字同时到达。
                if choice.finish_reason == "stop":
                    if not received_text:
                        raise IncompleteAnswer("模型没有返回文字")
                    return
                if choice.finish_reason == "length":
                    raise IncompleteAnswer("输出截断，请增大 --max-tokens 后重试")
                if choice.finish_reason is not None:
                    raise IncompleteAnswer(f"生成异常结束（{choice.finish_reason}）")
        raise IncompleteAnswer("连接结束，未收到正常结束信号")


async def display(key: str, question: str, max_tokens: int) -> None:
    start = perf_counter()
    count = 0
    first = None
    try:
        async with aclosing(stream_news(key, question, max_tokens=max_tokens)) as parts:
            async for text in parts:
                if first is None:
                    first = perf_counter() - start
                count += 1
                print(text, end="", flush=True)
    finally:
        if count:
            print(flush=True)
    total = perf_counter() - start
    print(
        f"首段文字 {first:.3f} 秒，完整回答 {total:.3f} 秒，共 {count} 个文本片段",
        file=sys.stderr,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "question", nargs="?", default="分两点说明图书馆的开放时间和座位有什么变化。"
    )
    parser.add_argument("--max-tokens", type=int, default=128)
    args = parser.parse_args()
    if not args.question.strip() or args.max_tokens < 1:
        parser.error("问题不能为空，max-tokens 必须为正整数")
    try:
        asyncio.run(display(read_key(), args.question, args.max_tokens))
    except APIStatusError as exc:
        sys.exit(f"请求失败（HTTP {exc.status_code}）")
    except IncompleteAnswer as exc:
        sys.exit(f"回答未完成，{exc}。")
    except (APIError, httpx.HTTPError) as exc:
        sys.exit(f"流式请求失败（{type(exc).__name__}），已显示的内容可能不完整。")
    except KeyboardInterrupt:
        sys.exit("已取消生成。")


if __name__ == "__main__":
    main()
