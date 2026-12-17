"""刷新凭证只通过认证路径的 HttpOnly Cookie 交付。"""

from time import time

from fastapi import Response
from pydantic import SecretStr

from app.core.config import SameSite
from app.core.errors import BusinessError, Error
from app.core.tokens import SESSION_TTL

COOKIE_NAME = "refresh_token"
COOKIE_PATH = "/api/v1/auth"


class RefreshCookie:
    def __init__(self, *, secure: bool = True, samesite: SameSite = "lax"):
        self.secure = secure
        self.samesite = samesite

    def set(
        self, response: Response, token: SecretStr, *, session_expires_at: int
    ) -> None:
        # 轮换只使用原会话剩余时间，禁止重新起算七天。
        remaining = session_expires_at - int(time())
        if remaining <= 0:
            raise BusinessError(Error.INVALID_REFRESH)
        response.headers["Cache-Control"] = "no-store"
        response.set_cookie(
            COOKIE_NAME,
            token.get_secret_value(),
            max_age=min(remaining, SESSION_TTL),
            path=COOKIE_PATH,
            secure=self.secure,
            httponly=True,
            samesite=self.samesite,
        )

    def clear(self, response: Response) -> None:
        response.headers["Cache-Control"] = "no-store"
        response.delete_cookie(
            COOKIE_NAME,
            path=COOKIE_PATH,
            secure=self.secure,
            httponly=True,
            samesite=self.samesite,
        )
