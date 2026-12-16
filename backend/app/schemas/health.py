from typing import Literal

from pydantic import BaseModel


class HealthResponse(BaseModel):
    code: Literal[0] = 0
    message: str = "服务运行正常"
    data: None = None
