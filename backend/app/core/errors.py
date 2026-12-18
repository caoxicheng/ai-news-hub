from enum import Enum


class Error(Enum):
    """HTTP 状态码、稳定的业务码和可公开的默认提示。"""

    LOGIN_REQUIRED = 401, 10001, "请先登录"
    TOKEN_EXPIRED = 401, 10002, "访问令牌已过期"
    INVALID_REFRESH = 400, 10003, "刷新凭证缺失或失效"
    INVALID_TOKEN = 401, 10004, "访问令牌无效"
    ACCOUNT_DISABLED = 403, 10005, "账号已禁用"
    INVALID_CREDENTIALS = 400, 10006, "用户名或密码错误"
    SESSION_EXPIRED = 401, 10007, "会话已失效，请重新登录"
    FORBIDDEN = 403, 10008, "无权操作"
    USERNAME_TAKEN = 409, 20001, "用户名已占用"
    WRONG_PASSWORD = 400, 20002, "原密码错误"
    AVATAR_TOO_LARGE = 413, 20003, "头像超过 5 MiB"
    AVATAR_FORMAT = 415, 20004, "头像格式不支持"
    AVATAR_INVALID = 422, 20005, "图片内容或像素数量无效"
    PASSWORD_UNCHANGED = 422, 20006, "新密码与原密码相同"
    NEWS_NOT_FOUND = 404, 30001, "新闻不存在或已下架"
    CATEGORY_NOT_FOUND = 404, 30002, "分类不存在或已禁用"
    NOTIFICATION_NOT_FOUND = 404, 31001, "消息不存在或不可见"
    CHAT_MISSING = 404, 32001, "会话不存在"
    CHAT_CHANGED = 409, 32002, "会话已更新，请重新打开"
    VALIDATION = 422, 40001, "请求参数校验失败"
    BAD_REQUEST = 400, 40002, "请求格式错误"
    METHOD_NOT_ALLOWED = 405, 40003, "请求方法不支持"
    RATE_LIMITED = 429, 40004, "请求过于频繁"
    INVALID_CURSOR = 400, 40005, "游标无效"
    ROUTE_NOT_FOUND = 404, 40006, "接口不存在"
    INTERNAL = 500, 50000, "服务内部异常"
    UNAVAILABLE = 503, 50001, "服务暂时不可用"

    def __init__(self, status: int, code: int, message: str):
        self.status = status
        self.code = code
        self.message = message


class BusinessError(Exception):
    def __init__(self, error: Error, *, retry_after: int | None = None):
        self.error = error
        self.retry_after = retry_after
        super().__init__(error.message)
