"""H5 的 Cookie 写操作保护，同源和跨域共用可信来源配置。"""

from fastapi import Request

from app.core.errors import BusinessError, Error

# 运行时由全局 CSRF 依赖校验，这里仅向 Swagger 声明请求头。
CSRF_DOCS = {
    "parameters": [
        {
            "in": "header",
            "name": "X-CSRF-Protection",
            "required": True,
            "schema": {"type": "string", "enum": ["1"], "default": "1"},
        }
    ]
}


COOKIE_WRITES = {
    ("POST", "/api/v1/auth/login"),
    ("POST", "/api/v1/auth/refresh"),
    ("POST", "/api/v1/auth/logout"),
    ("PUT", "/api/v1/users/me/password"),
}


def application_path(request: Request) -> str:
    # route.path 可能缺少 include_router 的前缀，使用已解码且不含查询串的完整路径。
    return request.scope["path"].removeprefix(request.scope.get("root_path", ""))


async def require_trusted_origin(request: Request) -> None:
    if (request.method, application_path(request)) not in COOKIE_WRITES:
        return

    origins = request.headers.getlist("origin")
    if (
        len(origins) != 1
        or origins[0] not in request.app.state.trusted_origins
        or request.headers.getlist("x-csrf-protection") != ["1"]
    ):
        raise BusinessError(Error.FORBIDDEN)
