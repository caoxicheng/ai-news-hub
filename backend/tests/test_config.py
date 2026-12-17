import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_defaults(monkeypatch):
    monkeypatch.delenv("AI_NEWS_APP_NAME", raising=False)
    monkeypatch.delenv("AI_NEWS_DEBUG", raising=False)
    settings = Settings(_env_file=None)
    assert settings.app_name == "AI掘金头条"
    assert settings.debug is False


def test_config_priority(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "AI_NEWS_APP_NAME=本地新闻\nAI_NEWS_DEBUG=true\n", encoding="utf-8"
    )
    monkeypatch.delenv("AI_NEWS_APP_NAME", raising=False)
    monkeypatch.setenv("AI_NEWS_DEBUG", "false")
    settings = Settings(_env_file=env_file)
    assert settings.app_name == "本地新闻"
    assert settings.debug is False


def test_compose_password(tmp_path, monkeypatch):
    monkeypatch.delenv("AI_NEWS_MYSQL_PASSWORD", raising=False)
    root = tmp_path / ".env"
    root.write_text(
        "AI_NEWS_MYSQL_PASSWORD=local-test\nAI_NEWS_MYSQL_ROOT_PASSWORD=root-test\n",
        encoding="utf-8",
    )
    settings = Settings(_env_file=(root, tmp_path / "backend" / ".env"))
    assert settings.mysql_password.get_secret_value() == "local-test"
    assert "local-test" not in repr(settings)
    assert "mysql_root_password" not in settings.model_dump()


@pytest.mark.parametrize(
    "values", [{"debug": "maybe"}, {"app_name": "  "}, {"mysql_port": 65536}]
)
def test_invalid_settings(values):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **values)
