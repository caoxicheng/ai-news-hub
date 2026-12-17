from typing import Literal

from pydantic import BaseModel


class Success[T](BaseModel):
    code: Literal[0] = 0
    message: str = "操作成功"
    data: T


class ErrorResponse(BaseModel):
    code: int
    message: str
    data: dict | None = None
