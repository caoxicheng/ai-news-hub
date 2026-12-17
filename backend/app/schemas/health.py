from typing import Literal

from app.schemas.response import ErrorResponse, Success


class HealthResponse(Success[None]):
    message: str = "服务运行正常"
    data: None = None


class DependencyErrorResponse(ErrorResponse):
    code: Literal[50001] = 50001
    data: None = None
