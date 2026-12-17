from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.news import NewsListItem


class FavoriteCount(BaseModel):
    count: int = Field(ge=0)


class FavoriteItem(BaseModel):
    id: str
    news_id: str
    favorited_at: datetime
    is_available: bool
    news: NewsListItem | None


class FavoriteState(BaseModel):
    news_id: str
    is_favorited: bool
    favorited_at: datetime | None
