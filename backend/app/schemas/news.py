from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class NewsQuery(BaseModel):
    category_id: int | None = Field(default=None, gt=0, le=2**32 - 1)
    keyword: str | None = Field(default=None, min_length=1, max_length=50)
    page_size: int = Field(default=10, ge=1, le=50)
    cursor: str | None = None

    @field_validator("keyword", mode="before")
    @classmethod
    def trim_keyword(cls, value):
        return value.strip() if isinstance(value, str) else value


class NewsFields(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    id: str = Field(pattern=r"^[1-9][0-9]{0,19}$")
    category_id: int = Field(gt=0)
    title: str
    summary: str | None
    cover_images: list[str]
    source: str
    published_at: datetime


class NewsListItem(NewsFields):
    view_count: int = Field(ge=0)


class PublicArticle(NewsFields):
    """只允许缓存与用户无关的稳定字段。"""

    content: str


class NewsDetail(PublicArticle):
    view_count: int = Field(ge=0)
    is_favorited: bool
