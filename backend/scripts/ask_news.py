"""第一课：通过 OpenAI Python SDK 向本机 Strata 发送一次新闻问答请求。"""

import argparse
import asyncio
import os
import sys
from getpass import getpass
from time import perf_counter

from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AsyncOpenAI,
    AuthenticationError,
    DefaultAsyncHttpxClient,
    omit,
)
from openai.types.chat import ChatCompletionMessageParam
from openai.types.chat.completion_create_params import ResponseFormat

BASE_URL = "http://127.0.0.1:18500/v1"
MODEL = "qwen4-35b-a3b-ud-q4_k_xl"
RULES = "你是新闻助手。仅根据给定新闻用中文作答。材料里没有的信息，请回答“新闻未提及”。"
NEWS = "云湾市图书馆从周五起将开放时间延长至晚上十点，新增三十个自习座位。"


def read_key() -> str:
    key = os.getenv("STRATA_API_KEY", "").strip()
    if not key and sys.stdin.isatty():
        key = getpass("请输入本机 Strata API Key（输入不回显）：").strip()
    if not key:
        sys.exit("未提供 Strata API Key。请在交互式终端运行。")
    return key


def local_client(api_key: str) -> AsyncOpenAI:
    # 只连接本机，不使用系统代理或跟随重定向。
    return AsyncOpenAI(
        base_url=BASE_URL,
        api_key=api_key,
        http_client=DefaultAsyncHttpxClient(trust_env=False, follow_redirects=False),
        timeout=60.0,
        max_retries=0,
    )


def news_messages(
    question: str, news: str, rules: str
) -> list[ChatCompletionMessageParam]:
    return [
        {"role": "system", "content": rules},
        {"role": "user", "content": f"新闻：{news}\n问题：{question}"},
    ]


async def ask_news(
    api_key: str,
    question: str,
    *,
    news: str = NEWS,
    rules: str = RULES,
    temperature: float = 0.0,
    max_tokens: int = 128,
    response_format: ResponseFormat | None = None,
):
    async with local_client(api_key) as client:
        return await client.chat.completions.create(
            model=MODEL,
            messages=news_messages(question, news, rules),
            temperature=temperature,
            max_tokens=max_tokens,
            stream=False,
            response_format=response_format if response_format is not None else omit,
            # Strata 的扩展参数，先关闭思考模式，便于观察输出长度。
            extra_body={"reasoning_effort": "off"},
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "question", nargs="?", default="用一句话概括这条新闻，保留时间和数字。"
    )
    parser.add_argument("--temperature", type=float, default=0.0)
    parser.add_argument("--max-tokens", type=int, default=128)
    args = parser.parse_args()
    if not 0 <= args.temperature <= 2 or args.max_tokens < 1:
        parser.error("temperature 应在 0～2 之间，max-tokens 必须为正整数")

    key = read_key()

    start = perf_counter()
    try:
        response = asyncio.run(
            ask_news(
                key,
                args.question,
                temperature=args.temperature,
                max_tokens=args.max_tokens,
            )
        )
    except AuthenticationError:
        sys.exit("认证失败，请检查当前 Strata 服务的 API Key。")
    except APITimeoutError:
        sys.exit("等待模型响应超时，请检查模型负载或缩短输出。")
    except APIConnectionError:
        sys.exit(f"无法连接 {BASE_URL}，请检查 Strata 服务和端口。")
    except APIStatusError as exc:
        sys.exit(f"Strata 返回 HTTP {exc.status_code}，请检查模型 ID 和请求参数。")

    if not response.choices:
        sys.exit("模型没有返回候选回答。")
    choice = response.choices[0]
    print("模型", response.model)
    print("回答", choice.message.content or "（无文本）")
    print("结束原因", choice.finish_reason)
    if choice.finish_reason == "length":
        print("回答可能被截断，可增大 --max-tokens 后重试。")
    if usage := response.usage:
        print(
            f"Token 用量  输入 {usage.prompt_tokens}  输出 {usage.completion_tokens}  总计 {usage.total_tokens}"
        )
    print(f"耗时 {perf_counter() - start:.2f} 秒")


if __name__ == "__main__":
    main()
