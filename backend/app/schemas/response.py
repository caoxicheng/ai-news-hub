from typing import Literal

from pydantic import BaseModel, Field


class Success[T](BaseModel):
    code: Literal[0] = 0
    message: str = "操作成功"
    data: T


class ErrorResponse(BaseModel):
    code: int
    message: str
    data: dict | None = None


class PageQuery(BaseModel):
    page_size: int = Field(default=10, ge=1, le=50)
    cursor: str | None = None


class Page[T](BaseModel):
    items: list[T]
    page_size: int
    has_more: bool
    next_cursor: str | None
