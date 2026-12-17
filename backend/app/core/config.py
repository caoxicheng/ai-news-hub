from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(BACKEND_DIR.parent / ".env", BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        env_prefix="AI_NEWS_",
        extra="ignore",  # 忽略 Compose 专用字段，如 MySQL 管理员密码
        str_strip_whitespace=True,
    )

    app_name: str = Field(default="AI掘金头条", min_length=1)
    debug: bool = False
    mysql_host: str = Field(default="127.0.0.1", min_length=1)
    mysql_port: int = Field(default=3307, ge=1, le=65535)
    mysql_database: str = Field(default="ai_news_hub", min_length=1)
    mysql_user: str = Field(default="ai_news", min_length=1)
    mysql_password: SecretStr | None = None

    redis_host: str = Field(default="127.0.0.1", min_length=1)
    redis_port: int = Field(default=6380, ge=1, le=65535)
