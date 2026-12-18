"""第十四课：比较长文截断、固定窗口、重叠窗口和按段落分块。"""

import argparse
import asyncio
import sys
from dataclasses import dataclass
from pathlib import Path

from openai import APIError

from scripts.ask_news import read_key
from scripts.embed_news import ollama_batch, rank
from scripts.rag_news import generate

REPORT = Path(__file__).with_name("river_report.md")
QUESTION = "夜间巡护用的红外相机每台采购价是多少，首批买了多少台？"
EVIDENCE = "夜间巡护用红外相机每台采购价为 860 元，首批购入 12 台。"
SIZE = 264
OVERLAP = 48


@dataclass(frozen=True)
class Chunk:
    start: int
    end: int
    text: str


def split(
    text: str, size: int, overlap: int = 0, *, paragraphs: bool = False
) -> list[Chunk]:
    """基于原文的字符区间 [start, end)，优先段落边界，超长段落回退到窗口切分。"""
    if not 0 <= overlap < size:
        raise ValueError("需要满足 0 ≤ overlap < size")
    chunks = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if paragraphs and end < len(text):
            boundary = text.rfind("\n\n", start + overlap + 1, end)
            if boundary >= 0:
                end = boundary + 2
        piece = text[start:end]
        if piece.strip():
            chunks.append(Chunk(start, end, piece))
        if end == len(text):
            break
        start = end - overlap
    return chunks


def variants(
    text: str, size: int = SIZE, overlap: int = OVERLAP
) -> dict[str, list[Chunk]]:
    return {
        "fixed": split(text, size),
        "overlap": split(text, size, overlap),
        "paragraph": split(text, size, paragraphs=True),
    }


def merge(text: str, chunks: list[Chunk]) -> list[Chunk]:
    """把命中的相邻或重叠区间合并，避免重复的原文占用上下文。"""
    merged = []
    for part in sorted(chunks, key=lambda c: c.start):
        if merged and part.start <= merged[-1].end:
            prev = merged.pop()
            end = max(prev.end, part.end)
            part = Chunk(prev.start, end, text[prev.start : end])
        merged.append(part)
    return merged


def search(
    query: list[float], chunks: list[Chunk], top: int
) -> list[tuple[Chunk, float]]:
    vectors = ollama_batch([c.text for c in chunks], first_is_query=False).vectors
    return [(chunks[i], score) for i, score in rank([query, *vectors])[:top]]


def sources(text, chunks):
    title = text.splitlines()[0].lstrip("# ")
    return [
        {
            "source": i,
            "title": title,
            "content": c.text,
            "location": f"{REPORT.name} 第 {c.start + 1} 至 {c.end} 字符",
        }
        for i, c in enumerate(merge(text, chunks), 1)
    ]


def run(args):
    text = REPORT.read_text(encoding="utf-8")
    groups = variants(text, args.size, args.overlap)
    print(f"样例 {len(text)} 字符，窗口上限 {args.size}，重叠实验 {args.overlap}")
    query = ollama_batch([args.question]).vectors[0]
    if args.question == QUESTION:
        print("前 1500 字包含完整证据", EVIDENCE in text[:1500])
    chosen = []
    for method, chunks in groups.items():
        hits = search(query, chunks, args.top)
        selected = [chunk for chunk, _ in hits]
        if method == args.method:
            chosen = selected
        print(
            f"{method} 共 {len(chunks)} 块，编码 {sum(len(c.text) for c in chunks)} 字符"
        )
        for chunk, score in hits:
            print(
                f"  {score:.4f}  [{chunk.start}, {chunk.end})  {chunk.text.strip().replace(chr(10), ' ')[:32]}"
            )
        if args.question == QUESTION:
            print(
                "  首块完整证据",
                EVIDENCE in selected[0].text,
                "合并后完整证据",
                any(EVIDENCE in c.text for c in merge(text, selected)),
            )
    context = sources(text, chosen)
    if args.show:
        for item in context:
            print(item["location"], item["content"], sep="\n")
    if args.answer:
        print(asyncio.run(generate(read_key(), args.question, context)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question", nargs="?", default=QUESTION)
    parser.add_argument("--top", type=int, choices=range(1, 6), default=1)
    parser.add_argument(
        "--method",
        choices=["fixed", "overlap", "paragraph"],
        default="paragraph",
        help="展示或生成使用的策略",
    )
    parser.add_argument("--show", action="store_true", help="展示合并后的原文")
    parser.add_argument(
        "--answer", action="store_true", help="调用 Strata 生成带引用的回答"
    )
    parser.add_argument("--size", type=int, default=SIZE, help="每块最多字符数")
    parser.add_argument(
        "--overlap", type=int, default=OVERLAP, help="重叠窗口重复的字符数"
    )
    args = parser.parse_args()
    if not 0 <= args.overlap < args.size or args.size - args.overlap < 8:
        parser.error("重叠量不能为负，每次窗口至少前进 8 字符")
    try:
        run(args)
    except ValueError as exc:
        sys.exit(str(exc))
    except APIError as exc:
        sys.exit(f"本地服务请求失败（{type(exc).__name__}）")


if __name__ == "__main__":
    main()
