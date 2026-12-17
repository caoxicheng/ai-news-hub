from collections import Counter
from xml.etree import ElementTree

from scripts.seed_news import PUBLIC, build_news


def test_news_seed():
    categories, stories = build_news()
    assert len(categories) == len({c.name for c in categories}) == 8
    assert not {"推荐", "热点"}.intersection(c.name for c in categories)
    assert Counter(a.category_id for a in stories) == {c.id: 50 for c in categories}
    assert len({a.title for a in stories}) == len({a.id for a in stories}) == 400
    assert {a.id: a.title for a in build_news()[1]} == {a.id: a.title for a in stories}
    assert len({a.view_count for a in stories}) < 400
    for c in categories:
        rows = sorted(
            (a for a in stories if a.category_id == c.id),
            key=lambda a: (a.published_at, a.id),
            reverse=True,
        )
        assert rows[9].published_at == rows[10].published_at
        assert {len(a.cover_images) for a in rows} == {0, 1, 3}
        assert any(a.summary is None for a in rows)
        assert any(a.summary for a in rows)
    for a in stories:
        assert len(set(a.cover_images)) == len(a.cover_images)
        assert "虚构新闻" in a.content and a.status == 1
    paths = {path for a in stories for path in a.cover_images}
    assert len(paths) == 24
    for path in paths:
        assert (
            ElementTree.parse(PUBLIC / path.lstrip("/")).getroot().tag.endswith("svg")
        )
