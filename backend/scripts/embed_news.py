"""第十课：在本地把问题和模拟新闻编码成中文句向量。"""

import argparse
import json
import math
import subprocess
import sys
from pathlib import Path

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from scripts import bge_local
from scripts.news_topics import TOPICS

QUESTION = "帮我找一些利用废旧电子设备保护生态环境的新闻。"
OLLAMA_MODEL = "qwen3-embedding:0.6b"


class Batch(BaseModel):
    model_config = ConfigDict(strict=True, allow_inf_nan=False)
    revision: int | str
    dimension: int = Field(gt=0)
    vectors: list[list[float]]


def apple_batch(texts: list[str]) -> Batch:
    try:
        result = subprocess.run(
            ["/usr/bin/swift", str(Path(__file__).with_name("zh_vectors.swift"))],
            input=json.dumps(texts, ensure_ascii=False),
            text=True,
            capture_output=True,
            check=True,
            timeout=60,
        )
        batch = Batch.model_validate_json(result.stdout)
    except (OSError, subprocess.SubprocessError, ValidationError) as exc:
        raise ValueError(
            "编码失败，请检查 macOS、Swift 工具链及简体中文句向量模型。"
        ) from exc
    return batch


def ollama_batch(texts: list[str], *, first_is_query: bool = True) -> Batch:
    if not texts or any(not text.strip() for text in texts):
        raise ValueError("请提供非空文本")
    # 建索引时整批都是文档，不能给每批第一篇误加查询指令。
    if first_is_query:
        query = (
            "Instruct: Given a search query, retrieve relevant Chinese news articles.\nQuery: "
            + texts[0]
        )
        texts = [query, *texts[1:]]
    try:
        response = httpx.post(
            "http://127.0.0.1:11434/api/embed",
            json={
                "model": OLLAMA_MODEL,
                "input": texts,
                "truncate": False,
            },
            trust_env=False,
            follow_redirects=False,
            timeout=90,
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise ValueError(
            f"本机 Ollama 请求失败（{type(exc).__name__}），请检查服务和 {OLLAMA_MODEL}。"
        ) from exc
    data = response.json()
    if not isinstance(data, dict) or not data.get("embeddings"):
        raise ValueError("Ollama 未返回向量")
    batch = Batch(revision=OLLAMA_MODEL, dimension=1024, vectors=data["embeddings"])
    if len(batch.vectors) != len(texts) or any(
        len(v) != batch.dimension for v in batch.vectors
    ):
        raise ValueError("Ollama 向量数量或维度与输入不匹配")
    return batch


def embed(texts: list[str], model: str = "bge", *, download: bool = False) -> Batch:
    if not texts or any(not text.strip() for text in texts):
        raise ValueError("请提供非空文本")
    if model == "bge":
        batch = Batch(
            revision=bge_local.REVISION,
            dimension=512,
            vectors=bge_local.encode(texts, download=download),
        )
    elif model == "apple":
        batch = apple_batch(texts)
    elif model == "ollama":
        batch = ollama_batch(texts)
    else:
        raise ValueError("未知编码模型")
    if len(batch.vectors) != len(texts) or any(
        len(v) != batch.dimension for v in batch.vectors
    ):
        raise ValueError("向量数量或维度与输入不匹配")
    return batch


def unit(vector: list[float]) -> list[float]:
    length = math.hypot(*vector)
    if not length:
        raise ValueError("零向量无法计算余弦相似度")
    return [value / length for value in vector]


def rank(vectors: list[list[float]]) -> list[tuple[int, float]]:
    # 批次第一行是问题，其余行依次对应各条新闻。
    query = unit(vectors[0])
    scores = [(i, math.sumprod(query, unit(v))) for i, v in enumerate(vectors[1:])]
    return sorted(scores, key=lambda item: item[1], reverse=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question", nargs="?", default=QUESTION)
    parser.add_argument("--model", choices=["bge", "apple", "ollama"], default="bge")
    parser.add_argument(
        "--download",
        action="store_true",
        help="允许从 Hugging Face 下载缺失的 BGE 文件",
    )
    parser.add_argument(
        "--titles-only", action="store_true", help="仅编码标题，默认合并标题和导语"
    )
    parser.add_argument("--top", type=int, default=5, help="展示最相近的前几条")
    parser.add_argument(
        "--vector", action="store_true", help="仅输出问题的完整向量 JSON"
    )
    args = parser.parse_args()
    topics = [
        (category, title, lead)
        for category, items in TOPICS.items()
        for title, lead in items
    ]
    if not 1 <= args.top <= len(topics):
        parser.error(f"top 应在 1 至 {len(topics)} 之间")
    texts = [args.question.strip()]
    if not args.vector:
        texts.extend(
            title if args.titles_only else f"{title}。{lead}。"
            for _, title, lead in topics
        )
    try:
        batch = embed(texts, args.model, download=args.download)
        if args.vector:
            print(batch.model_dump_json())
            return
        results = rank(batch.vectors)
    except (OSError, ValueError) as exc:
        sys.exit(str(exc))
    print(
        f"{args.model} · 修订版 {str(batch.revision)[:8]} · 矩阵 {len(texts)} × {batch.dimension}"
    )
    print("问题", texts[0])
    print("前 8 维", [round(x, 6) for x in batch.vectors[0][:8]])
    print("候选文本", "仅标题" if args.titles_only else "标题和导语")
    for position, (i, score) in enumerate(results[: args.top], start=1):
        category, title, _ = topics[i]
        print(f"{position:2}. {score:.4f}  [{category}] {title}")


if __name__ == "__main__":
    main()
