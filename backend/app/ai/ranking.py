import math
import re
from collections import Counter


def terms(text: str) -> list[str]:
    result = []
    for word in re.findall(r"[一-鿿]+|[a-z0-9]+", text.lower()):
        if word.isascii() or len(word) == 1:
            result.append(word)
        else:
            result.extend(word[i : i + 2] for i in range(len(word) - 1))
    return result


def bm25(question: str, docs: dict[int, str]) -> list[int]:
    # 教学用小语料，直接统计词频和包含各词的文档数。
    counts = {i: Counter(terms(text)) for i, text in docs.items()}
    total = sum(c.total() for c in counts.values())
    if not total:
        return []
    n = len(counts)
    average = total / n
    df = Counter(t for c in counts.values() for t in c)
    query = sorted(set(terms(question)))
    k1, b = 1.2, 0.75
    scores = {}
    for i, c in counts.items():
        norm = k1 * (1 - b + b * c.total() / average)
        score = sum(
            math.log1p((n - df[t] + 0.5) / (df[t] + 0.5))
            * c[t]
            * (k1 + 1)
            / (c[t] + norm)
            for t in query
            if c[t]
        )
        if score:
            scores[i] = score
    return sorted(scores, key=scores.get, reverse=True)


def fuse(*lists: list[int]) -> dict[int, float]:
    scores = Counter()
    for ids in lists:
        for rank, i in enumerate(dict.fromkeys(ids), 1):
            scores[i] += 1 / (60 + rank)
    return dict(scores.most_common())


def plain_content(text: str) -> str:
    # 模拟新闻插图的文件名也带数字，不能当作正文证据。
    return re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)


def numeric_order(question: str, rows: list[dict]) -> list[int]:
    # 演示精确数字约束，同分保留融合顺序。
    numbers = set(re.findall(r"\d+", question))

    def matches(row):
        return len(
            numbers.intersection(
                re.findall(r"\d+", row["title"] + " " + plain_content(row["content"]))
            )
        )

    return [r["id"] for r in sorted(rows, key=matches, reverse=True)]
