"""仅负责访问令牌签发与验证。账号与会话状态由认证依赖核对。"""

from hashlib import sha256
from secrets import token_urlsafe
from time import time
from typing import Literal

import jwt
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError

from app.core.errors import BusinessError, Error

ISSUER = "ai-news-hub"
AUDIENCE = "ai-news-api"
ACCESS_TTL = 1800
SESSION_TTL = 7 * 24 * 60 * 60


def new_refresh_token() -> SecretStr:
    """每次登录或刷新均生成独立的 256 位随机凭证。"""
    return SecretStr(token_urlsafe(32))


def refresh_digest(token: SecretStr) -> str:
    """用于 Redis 查找，避免将可直接使用的刷新凭证写入存储。"""
    return sha256(token.get_secret_value().encode()).hexdigest()


class AccessClaims(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    iss: str
    aud: str
    type: Literal["access"]
    sub: str = Field(pattern=r"^[1-9][0-9]{0,19}$")
    sid: str = Field(min_length=1)
    auth_version: int = Field(ge=1)
    iat: int
    exp: int


class AccessTokens:
    def __init__(self, secret: SecretStr):
        if len(secret.get_secret_value().strip()) < 32:
            raise ValueError("JWT 密钥至少需要 32 个字符")
        self._secret = secret

    def issue(
        self, *, user_id: int, sid: str, auth_version: int, session_expires_at: int
    ) -> tuple[str, int]:
        """会话截止时间使用 Unix 秒。返回 JWT 和本次有效秒数。"""
        now = int(time())
        deadline = min(now + ACCESS_TTL, session_expires_at)
        if deadline <= now:
            raise BusinessError(Error.SESSION_EXPIRED)
        claims = AccessClaims(
            iss=ISSUER,
            aud=AUDIENCE,
            type="access",
            sub=str(user_id),
            sid=sid,
            auth_version=auth_version,
            iat=now,
            exp=deadline,
        )
        token = jwt.encode(
            claims.model_dump(), self._secret.get_secret_value(), algorithm="HS256"
        )
        return token, deadline - now

    def verify(self, token: str) -> AccessClaims:
        try:
            payload = jwt.decode(
                token,
                self._secret.get_secret_value(),
                algorithms=["HS256"],
                issuer=ISSUER,
                audience=AUDIENCE,
                options={
                    "require": list(AccessClaims.model_fields),
                    "strict_aud": True,
                },
            )
            claims = AccessClaims.model_validate(payload)
        except jwt.ExpiredSignatureError:
            raise BusinessError(Error.TOKEN_EXPIRED) from None
        except (jwt.InvalidTokenError, ValidationError, TypeError, OverflowError):
            raise BusinessError(Error.INVALID_TOKEN) from None
        if not 0 < claims.exp - claims.iat <= ACCESS_TTL:
            raise BusinessError(Error.INVALID_TOKEN)
        return claims
