from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[2] / ".env",
        env_file_encoding="utf-8",
        env_prefix="AI_NEWS_",
        str_strip_whitespace=True,
    )

    app_name: str = Field(default="AI掘金头条", min_length=1)
    debug: bool = False
