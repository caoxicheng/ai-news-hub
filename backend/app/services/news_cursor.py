"""新闻游标只用于定位，分类和可见性由查询独立校验。"""

import base64
import re
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.errors import BusinessError, Error
from app.schemas.news import NewsListItem, NewsQuery


class NewsCursor(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    scope: Literal["news"]
    category_id: int | None
    keyword: str | None
    published_at: str
    id: int = Field(gt=0, le=2**64 - 1)


def encode_cursor(query: NewsQuery, last: NewsListItem) -> str:
    position = NewsCursor(
        scope="news",
        category_id=query.category_id,
        keyword=query.keyword,
        published_at=last.published_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        id=int(last.id),
    )
    return (
        base64.urlsafe_b64encode(position.model_dump_json().encode())
        .decode()
        .rstrip("=")
    )


def decode_cursor(query: NewsQuery) -> tuple[datetime, int] | None:
    token = query.cursor
    if token is None:
        return None
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,1024}", token):
        raise BusinessError(Error.INVALID_CURSOR)
    try:
        raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
        position = NewsCursor.model_validate_json(raw)
        timestamp = datetime.strptime(position.published_at, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        raise BusinessError(Error.INVALID_CURSOR) from None
    if (
        position.category_id != query.category_id
        or position.keyword != query.keyword
        or timestamp.year < 1000
        or timestamp.strftime("%Y-%m-%dT%H:%M:%SZ") != position.published_at
    ):
        raise BusinessError(Error.INVALID_CURSOR)
    return timestamp, position.id
