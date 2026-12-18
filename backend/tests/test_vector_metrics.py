"""第十一课的几何关系和排序方向，离线运行。"""

import pytest

from scripts.embed_news import rank, unit
from scripts.vector_metrics import compare, rankings


def test_different_winners():
    scores = [compare([3, 0], v) for v in ([1, 0], [4, 3], [3, 1])]
    assert scores[1].dot == 12
    assert scores[1].distance == pytest.approx(10**0.5)
    assert scores[1].cosine == pytest.approx(0.8)
    assert rankings(scores) == {
        "点积": [1, 2, 0],
        "欧氏距离": [2, 0, 1],
        "余弦相似度": [0, 2, 1],
    }


def test_unit_rankings_match_previous_lesson():
    vectors = [[3, 0], [1, 0], [4, 3], [3, 1], [-3, 0], [0, 2]]
    scores = [compare(unit(vectors[0]), unit(v)) for v in vectors[1:]]
    for s in scores:
        assert s.dot == pytest.approx(s.cosine)
        assert s.distance**2 == pytest.approx(2 - 2 * s.cosine)
    expected = [i for i, _ in rank(vectors)]
    assert all(order == expected for order in rankings(scores).values())


@pytest.mark.parametrize("a,b", [([], []), ([1], [1, 2]), ([0, 0], [1, 0])])
def test_invalid_cosine(a, b):
    with pytest.raises(ValueError):
        compare(a, b)
