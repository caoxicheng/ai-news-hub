from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import app, create_app


def test_health():
    with TestClient(app) as client:
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json() == {"code": 0, "message": "服务运行正常", "data": None}


def test_openapi():
    settings = Settings(_env_file=None, app_name="新闻测试站", debug=True)
    test_app = create_app(settings)
    assert test_app.debug is True
    with TestClient(test_app) as client:
        schema = client.get("/openapi.json").json()
        assert schema["info"]["title"] == "新闻测试站"
        assert "200" in schema["paths"]["/health"]["get"]["responses"]
