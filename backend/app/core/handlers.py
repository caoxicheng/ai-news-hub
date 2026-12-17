import logging
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.core.errors import BusinessError, Error
from app.db.session import DatabaseUnavailable
from app.dependencies.csrf import application_path
from app.schemas.response import ErrorResponse

logger = logging.getLogger(__name__)

HTTP_ERRORS = {
    401: Error.LOGIN_REQUIRED,
    403: Error.FORBIDDEN,
    404: Error.ROUTE_NOT_FOUND,
    405: Error.METHOD_NOT_ALLOWED,
    422: Error.VALIDATION,
    429: Error.RATE_LIMITED,
    503: Error.UNAVAILABLE,
}

FIELD_MESSAGES = {
    "weak_password": "请更换常见或重复的弱密码",
    "too_short": "长度不足",
    "too_long": "长度超出限制",
    "string_pattern_mismatch": "格式不符合要求",
    "missing": "缺少必填字段",
    "extra_forbidden": "不允许提交此字段",
    "bool_type": "请提供布尔值",
    "string_type": "请提供字符串",
    "string_too_short": "长度不足",
    "string_too_long": "长度超出限制",
    "int_parsing": "请提供整数",
    "int_type": "请提供整数",
}


def error_response(
    error: Error,
    *,
    message: str | None = None,
    data: dict | None = None,
    headers: dict[str, str] | None = None,
    status: int | None = None,
    retry_after: int | None = None,
) -> JSONResponse:
    headers = dict(headers or {})
    if error.status == 401:
        headers.setdefault("WWW-Authenticate", "Bearer")
    if error is Error.RATE_LIMITED:
        seconds = max(1, retry_after or 1)
        headers["Retry-After"] = str(seconds)
        data = {"retry_after": seconds}
    body = ErrorResponse(code=error.code, message=message or error.message, data=data)
    return JSONResponse(
        body.model_dump(), status_code=status or error.status, headers=headers
    )


def register_handlers(app: FastAPI) -> None:
    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request.state.request_id = uuid4().hex
        try:
            response = await call_next(request)
        except Exception as exc:  # noqa: BLE001 - HTTP 边界统一兜底，避免调试页泄露详情
            # 避免输出原始请求、凭证、异常文本或 SQL 参数。
            logger.error(
                "request_id=%s route=%s error=%s",
                request.state.request_id,
                getattr(request.scope.get("route"), "path", "-"),
                type(exc).__name__,
            )
            response = error_response(Error.INTERNAL)
        response.headers["X-Request-ID"] = request.state.request_id
        path = application_path(request)
        if path.startswith("/api/v1/auth/") or path in {
            "/api/v1/users/me",
            "/api/v1/users/me/password",
        }:
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(BusinessError)
    async def business_error(request: Request, exc: BusinessError):
        return error_response(exc.error, retry_after=exc.retry_after)

    @app.exception_handler(DatabaseUnavailable)
    async def database_unavailable(request: Request, exc: DatabaseUnavailable):
        return error_response(Error.UNAVAILABLE, message="数据库暂时不可用")

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        errors = []
        for item in exc.errors():
            if item["type"] == "json_invalid":
                return error_response(Error.BAD_REQUEST)
            # 不回传 input、ctx 或自定义校验器的错误文本。
            loc = item["loc"]
            field = ".".join(map(str, loc[1:])) or (str(loc[0]) if loc else "body")
            errors.append(
                {
                    "field": field,
                    "message": FIELD_MESSAGES.get(item["type"], "字段值不合法"),
                }
            )
        return error_response(Error.VALIDATION, data={"errors": errors})

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        fallback = Error.INTERNAL if exc.status_code >= 500 else Error.BAD_REQUEST
        error = HTTP_ERRORS.get(exc.status_code, fallback)
        headers = {k.lower(): v for k, v in (exc.headers or {}).items()}
        hints = {}
        if "allow" in headers:
            hints["Allow"] = headers["allow"]
        if "www-authenticate" in headers:
            hints["WWW-Authenticate"] = headers["www-authenticate"]
        retry = headers.get("retry-after", "")
        return error_response(
            error,
            headers=hints,
            status=exc.status_code,
            retry_after=int(retry) if retry.isdecimal() else None,
        )
