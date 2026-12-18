"""第十一课：比较点积、欧氏距离与余弦相似度。默认离线，--news 使用本机 Ollama。"""

import argparse
import math
import sys
from dataclasses import dataclass

from scripts.embed_news import QUESTION, embed, unit
from scripts.news_topics import TOPICS


@dataclass(frozen=True)
class Scores:
    dot: float
    distance: float
    cosine: float


def compare(query: list[float], document: list[float]) -> Scores:
    if not query or len(query) != len(document):
        raise ValueError("向量必须非空且维度相同")
    return Scores(
        dot=math.sumprod(query, document),
        distance=math.dist(query, document),
        cosine=math.sumprod(unit(query), unit(document)),
    )


def rankings(scores: list[Scores]) -> dict[str, list[int]]:
    indexes = range(len(scores))
    return {
        "点积": sorted(indexes, key=lambda i: -scores[i].dot),
        "欧氏距离": sorted(indexes, key=lambda i: scores[i].distance),
        "余弦相似度": sorted(indexes, key=lambda i: -scores[i].cosine),
    }


def report(names: list[str], vectors: list[list[float]], top: int):
    scores = [compare(vectors[0], v) for v in vectors[1:]]
    orders = rankings(scores)
    print("按余弦排序      点积   欧氏距离   余弦相似度")
    for i in orders["余弦相似度"][:top]:
        s = scores[i]
        print(f"{s.dot:19.6f} {s.distance:10.6f} {s.cosine:12.6f}  {names[i]}")
    if all(order == orders["点积"] for order in orders.values()):
        print(f"三种方法对全部 {len(names)} 个候选的排序一致")
    else:
        for label, order in orders.items():
            print(label, " → ".join(names[i] for i in order[:top]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--news", action="store_true", help="使用第十课的 80 个新闻选题"
    )
    parser.add_argument("--question", default=QUESTION, help="新闻检索问题")
    args = parser.parse_args()
    if not args.news:
        names = ["A(1,0)", "B(4,3)", "C(3,1)"]
        vectors = [[3, 0], [1, 0], [4, 3], [3, 1]]
        print("原始向量，问题 Q(3,0)")
        report(names, vectors, 3)
        print("全部归一化后（名称仍标原坐标）")
        report(names, [unit(v) for v in vectors], 3)
        return

    topics = [item for items in TOPICS.values() for item in items]
    texts = [args.question, *(f"{title}。{lead}。" for title, lead in topics)]
    try:
        vectors = embed(texts, "ollama").vectors
        print("问题", args.question)
        print(
            f"与单位长度的最大偏差 {max(abs(math.hypot(*v) - 1) for v in vectors):.2e}"
        )
        report([title for title, _ in topics], vectors, 5)
    except ValueError as exc:
        sys.exit(str(exc))


if __name__ == "__main__":
    main()
