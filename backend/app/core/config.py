from pathlib import Path
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
SameSite = Literal["lax", "strict", "none"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(BACKEND_DIR.parent / ".env", BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        env_prefix="AI_NEWS_",
        extra="ignore",  # 忽略 Compose 专用字段，如 MySQL 管理员密码
        str_strip_whitespace=True,
        hide_input_in_errors=True,
    )

    app_name: str = Field(default="AI掘金头条", min_length=1)
    debug: bool = False
    avatar_dir: Path = BACKEND_DIR / "uploads" / "avatars"
    password_change_limit: int = Field(default=5, ge=1)
    view_limit: int = Field(default=60, ge=1)
    avatar_limit: int = Field(default=5, ge=1)
    register_limit: int = Field(default=10, ge=1)
    login_ip_limit: int = Field(default=30, ge=1)
    login_account_limit: int = Field(default=10, ge=1)
    mysql_host: str = Field(default="127.0.0.1", min_length=1)
    mysql_port: int = Field(default=3307, ge=1, le=65535)
    mysql_database: str = Field(default="ai_news_hub", min_length=1)
    mysql_user: str = Field(default="ai_news", min_length=1)
    mysql_password: SecretStr | None = None

    strata_key: SecretStr | None = None
    strata_url: str = "http://127.0.0.1:18500/v1"
    strata_model: str = "qwen4-35b-a3b-ud-q4_k_xl"
    ollama_url: str = "http://127.0.0.1:11434"
    qdrant_url: str = "http://127.0.0.1:6333"

    redis_host: str = Field(default="127.0.0.1", min_length=1)
    redis_port: int = Field(default=6380, ge=1, le=65535)

    jwt_secret: SecretStr | None = Field(default=None, min_length=32)
    cookie_secure: bool = True
    cookie_samesite: SameSite = "lax"
    cors_enabled: bool = False
    trusted_origins: tuple[str, ...] = (
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    )

    @model_validator(mode="after")
    def check_cookie_policy(self) -> Self:
        if self.cookie_samesite == "none" and not self.cookie_secure:
            raise ValueError("SameSite=None 必须同时启用 Secure")
        return self

    @field_validator("trusted_origins")
    @classmethod
    def validate_origins(cls, origins: tuple[str, ...]) -> tuple[str, ...]:
        if not origins:
            raise ValueError("至少配置一个可信来源")
        for origin in origins:
            url = urlsplit(origin)
            if (
                url.scheme not in {"http", "https"}
                or not url.hostname
                or url.username is not None
                or "*" in origin
                or any(c.isspace() for c in origin)
                or origin != f"{url.scheme}://{url.netloc}"
                or url.port == 0
            ):
                raise ValueError("可信来源只能包含协议、主机和可选端口")
        return origins
