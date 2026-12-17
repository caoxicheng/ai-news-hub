"""本地开发库新闻种子。默认预览，显式 --apply 才写入。"""

import argparse
import asyncio
from datetime import datetime, timedelta
from pathlib import Path

from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.db.redis import build_redis
from app.db.session import build_engine, transaction
from app.models import Category, News, Notification, UserSettings
from app.services.categories import CATEGORY_KEY
from app.services.news import HOT_KEY, first_page_key
from scripts.news_topics import TOPICS

PUBLIC = Path(__file__).resolve().parents[2] / "frontend" / "public"
NOTICE = "模拟公告｜八个新闻频道已开放"
CITIES = ("云湾", "松屿", "星桥", "南汀", "澄川")
ISSUES = (
    (
        "现场",
        "首日见闻",
        "首日，{n}名体验者分组走访了现场。大家问得最多的是，第一次到访应该从哪里开始。",
        "工作人员把原先集中在入口的图示分散到沿途各站，并安排专人解答问题。",
    ),
    (
        "观察",
        "一周后的变化",
        "过去一周，记录员收到了{n}份反馈。工作日到访者关心时间安排，周末到访者则更在意同行人员能否一起参加。",
        "下一轮将把预约时段和现场名额分别列出，让两种安排更容易比较。",
    ),
    (
        "图解",
        "从筹备到落地",
        "筹备组整理了{n}张工作照片，从第一次勘察到正式开放，每个阶段都配有一份简短说明。",
        "其中一组对照图保留了修改前后的设计，读者可以沿时间线查看每次调整的原因。",
    ),
    (
        "访谈",
        "幕后团队谈细节",
        "团队回看了{n}条试运行记录。负责人说，最费时间的是把专业人员习惯的术语换成第一次接触的人也能理解的说法。",
        "在下一场交流会上，团队将邀请参与者自己讲解流程，记录容易引起误解的地方。",
    ),
    (
        "回访",
        "下一阶段怎么安排",
        "首轮结束后，组织者从回访问卷中挑出{n}条具体建议，按场地、时间与信息发布分成三组。",
        "第二阶段会在原有安排之外增加一次公开答疑。暂时无法实施的建议也会附上原因。",
    ),
)


def build_news() -> tuple[list[Category], list[News]]:
    categories, articles = [], []
    for index, (name, topics) in enumerate(TOPICS.items()):
        cid = 101 + index
        categories.append(
            Category(id=cid, name=name, sort_order=10 * (index + 1), is_enabled=1)
        )
        for number in range(50):
            topic, detail = topics[
                (number % 10 + (number // 10) * 3 + index * 3) % len(topics)
            ]
            angle = (number // 10 + index + number % 10) % 5
            label, suffix, intro, followup = ISSUES[angle]
            city = CITIES[(angle + index) % 5]
            rank = number * 8 + index
            # 每组首屏交错展示八个频道，第 10、11 条同秒发布以验证复合游标。
            slot = number - 1 if number and number % 10 == 0 else number
            article_id = 10001 + index * 50 + number
            count = (1, 3, 0, 1, 1)[(rank + number) % 5]
            images = [
                f"/images/news/{cid}-{(number + j) % 3}.svg" for j in range(count)
            ]
            lead = f"{city}市，{detail}。"
            context = intro.format(n=21 + article_id * 43 % 158)
            paragraphs = [lead, context]
            if images:
                paragraphs.append(f"![{name}频道插图]({images[0]})")
            paragraphs.extend(
                ["## 后续安排", followup, "> 虚构新闻，仅用于 AI掘金头条项目演示。"]
            )
            articles.append(
                News(
                    id=article_id,
                    category_id=cid,
                    title=f"{city}{label}｜{topic}，{suffix}",
                    summary=None if rank % 9 == 0 else lead + context,
                    content="\n\n".join(paragraphs),
                    cover_images=images,
                    source=f"模拟资讯·{name}",
                    view_count=((rank * 137) % 193) * 31,
                    status=1,
                    published_at=datetime(2026, 12, 15, 10) - timedelta(hours=slot * 3),
                )
            )
    return categories, articles


async def add_notices(session: AsyncSession) -> int:
    # 用设置行锁串行化重复导入，跳过关闭普通通知的用户。
    recipients = await session.scalars(
        select(UserSettings.user_id)
        .where(UserSettings.notification_enabled == 1)
        .order_by(UserSettings.user_id)
        .with_for_update()
    )
    sent = set(
        await session.scalars(
            select(Notification.user_id)
            .where(Notification.type == 1, Notification.title == NOTICE)
            .with_for_update()
        )
    )
    pending = set(recipients) - sent
    for uid in sorted(pending):
        session.add(
            Notification(
                user_id=uid,
                type=1,
                title=NOTICE,
                content="首页已准备好科技、人工智能、财经等频道。这里的报道均为虚构内容，欢迎体验分类浏览和收藏。",
            )
        )
    return len(pending)


async def insert_missing(
    session: AsyncSession,
    categories: list[Category],
    articles: list[News],
    notices: bool,
):
    existing = {
        row.id: row.name
        for row in await session.execute(select(Category.id, Category.name))
    }
    new_categories = []
    for item in categories:
        if existing.get(item.id) == item.name:
            continue
        if item.id in existing or item.name in existing.values():
            raise ValueError(f"分类冲突：{item.id} {item.name}")
        new_categories.append(item)

    ids = [article.id for article in articles]
    rows = await session.execute(
        select(News.id, News.category_id, News.title, News.source).where(
            News.id.in_(ids)
        )
    )
    known = {row.id: (row.category_id, row.title, row.source) for row in rows}
    new_articles = []
    for article in articles:
        if article.id not in known:
            new_articles.append(article)
        elif known[article.id] != (article.category_id, article.title, article.source):
            raise ValueError(f"新闻 ID 冲突：{article.id}")
    session.add_all(new_categories)
    await session.flush()
    session.add_all(new_articles)
    count = await add_notices(session) if notices else 0
    return len(new_categories), len(new_articles), count


async def seed(settings: Settings, *, notices: bool = True):
    categories, articles = build_news()
    keys = [CATEGORY_KEY, first_page_key(None), HOT_KEY]
    keys.extend(first_page_key(c.id) for c in categories)
    keys.extend(
        f"news:{kind}:{a.id}"
        for a in articles
        for kind in ("detail", "related", "missing")
    )
    engine = build_engine(settings)
    try:
        async with (
            async_sessionmaker(engine, expire_on_commit=False)() as session,
            transaction(session),
        ):
            counts = await insert_missing(session, categories, articles, notices)
    finally:
        await engine.dispose()
    try:
        async with build_redis(settings) as redis:
            cleared = await redis.delete(*keys)
    except (RedisError, OSError) as exc:
        raise RuntimeError(
            "MySQL 已提交，新闻缓存失效失败。恢复 Redis 后可重跑。"
        ) from exc
    return (*counts, cleared)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply", action="store_true", help="写入项目本地 Compose 开发库"
    )
    parser.add_argument("--no-notices", action="store_true", help="不生成模拟公告")
    args = parser.parse_args()
    categories, articles = build_news()
    images = {path for a in articles for path in a.cover_images}
    for path in images:
        if not (PUBLIC / path.lstrip("/")).is_file():
            raise SystemExit(f"缺少本地插图：{path}")
    print(
        f"种子：{len(categories)} 个分类，{len(articles)} 篇新闻，{len(images)} 张插图"
    )
    if not args.apply:
        print("仅预览，未连接数据库。")
        return
    settings = Settings()
    if (
        settings.mysql_host,
        settings.mysql_port,
        settings.mysql_database,
        settings.redis_host,
        settings.redis_port,
    ) != ("127.0.0.1", 3307, "ai_news_hub", "127.0.0.1", 6380):
        raise SystemExit("仅允许本项目本地 Compose 开发库。")
    added = asyncio.run(seed(settings, notices=not args.no_notices))
    print("新增分类 {}，新闻 {}，公告 {}，清除新闻缓存 {}".format(*added))


if __name__ == "__main__":
    main()
