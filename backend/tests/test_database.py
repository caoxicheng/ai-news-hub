from unittest.mock import AsyncMock

from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.session import get_session
from app.main import create_app


def make_app():
    return create_app(Settings(_env_file=None, mysql_password=None))


def test_no_database_config():
    with TestClient(make_app()) as client:
        assert client.get("/health").status_code == 200
        response = client.get("/health/db")
        assert response.status_code == 503
        assert response.json()["code"] == 50001


def test_database_query():
    app = make_app()
    session = AsyncMock(spec=AsyncSession)
    session.scalar.return_value = 1
    app.dependency_overrides[get_session] = lambda: session
    with TestClient(app) as client:
        response = client.get("/health/db")
        assert response.status_code == 200
        assert response.json()["code"] == 0
        session.scalar.assert_awaited_once()
        session.commit.assert_not_awaited()


def test_database_error_is_sanitized():
    app = make_app()
    session = AsyncMock(spec=AsyncSession)
    session.scalar.side_effect = OperationalError("SELECT 1", {}, Exception("private"))
    app.dependency_overrides[get_session] = lambda: session
    with TestClient(app) as client:
        response = client.get("/health/db")
        assert response.status_code == 503
        assert response.json() == {
            "code": 50001,
            "message": "数据库暂时不可用",
            "data": None,
        }
        assert client.get("/health").status_code == 200
