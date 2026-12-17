from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.news import NewsListItem


class BrowsingHistoryItem(BaseModel):
    id: str
    news_id: str
    view_count: int = Field(ge=1)
    first_viewed_at: datetime
    last_viewed_at: datetime
    is_available: bool
    news: NewsListItem | None
