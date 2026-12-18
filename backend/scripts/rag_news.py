"""第十三课：检索站内模拟新闻，生成带原文依据的回答。"""

import argparse
import asyncio
import json
import sys

import httpx
from openai import APIError
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.ai.evidence import INSUFFICIENT, RULES, Answer, build_context, render
from app.db.session import DatabaseUnavailable
from scripts.ask_news import ask_news, read_key
from scripts.vector_news import URL, retrieve_articles

QUESTION = (
    "站内有哪些利用闲置手机观察候鸟的报道？请结合不同城市的报道总结做法和后续安排。"
)


async def generate(key: str, question: str, sources: list[dict]) -> str:
    if not sources:
        return INSUFFICIENT
    response = await ask_news(
        key,
        question,
        news=json.dumps(sources, ensure_ascii=False),
        rules=RULES,
        max_tokens=1024,
        response_format={"type": "json_object"},
    )
    if not response.choices:
        raise ValueError("模型未返回候选回答")
    choice = response.choices[0]
    if (
        choice.finish_reason != "stop"
        or choice.message.refusal
        or not choice.message.content
    ):
        raise ValueError("模型未正常完成回答")
    return render(Answer.model_validate_json(choice.message.content), sources)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question", nargs="?", default=QUESTION)
    parser.add_argument("--top", type=int, choices=range(1, 6), default=3)
    parser.add_argument("--category", type=int, help="限定频道 ID")
    parser.add_argument("--trace", action="store_true", help="显示召回排名和相似度")
    parser.add_argument(
        "--context-only", action="store_true", help="只查看发送给模型的新闻资料"
    )
    args = parser.parse_args()
    question = args.question.strip()
    if not 1 <= len(question) <= 500 or (
        args.category is not None and args.category < 1
    ):
        parser.error("问题限 1 至 500 字，频道 ID 必须为正数")
    try:
        with httpx.Client(base_url=URL, trust_env=False, timeout=30) as client:
            hits = retrieve_articles(client, question, args.top, args.category)
        if args.trace:
            for i, (score, row) in enumerate(hits, 1):
                print(
                    f"召回 {i}  {score:.4f}  {row['id']}  {row['title']}",
                    file=sys.stderr,
                )
        sources = build_context(hits)
        if args.context_only:
            print(json.dumps(sources, ensure_ascii=False, indent=2))
        elif not sources:
            print(INSUFFICIENT)
        else:
            print(asyncio.run(generate(read_key(), question, sources)))
    except ValidationError:
        sys.exit("配置、向量或模型回答未通过格式校验")
    except ValueError as exc:
        sys.exit(str(exc))
    except (DatabaseUnavailable, SQLAlchemyError, httpx.HTTPError, APIError) as exc:
        sys.exit(f"本地检索或生成失败（{type(exc).__name__}），请检查服务。")


if __name__ == "__main__":
    main()
