from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class NotificationFields(BaseModel):
    id: str
    type: Literal[1, 2, 3]
    title: str
    is_read: bool
    read_at: datetime | None
    created_at: datetime


class NotificationListItem(NotificationFields):
    preview: str = Field(max_length=80)


class NotificationDetail(NotificationFields):
    content: str


class UnreadCount(BaseModel):
    count: int = Field(ge=0)


class ReadState(BaseModel):
    id: str
    is_read: Literal[True] = True
    read_at: datetime


class ReadAllResult(BaseModel):
    updated_count: int = Field(ge=0)
