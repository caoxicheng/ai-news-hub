"""用 V1 接口清单核对 OpenAPI，避免接口路径或认证声明悄悄改变。"""

import re
from pathlib import Path

from app.main import app


def test_v1_routes_and_auth():
    document = (Path(__file__).resolve().parents[2] / "docs/api.md").read_text(
        encoding="utf-8"
    )
    rows = re.findall(
        r"^\| [A-Z]+-\d+ \| (\w+) (/\S+) \| (\S+) \|", document, re.MULTILINE
    )
    expected = {(f"/api/v1{path}", method.lower()): mode for method, path, mode in rows}
    operations = {
        (path, method): operation
        for path, methods in app.openapi()["paths"].items()
        if path.startswith("/api/v1/")
        for method, operation in methods.items()
    }
    assert len(expected) == 33
    assert operations.keys() == expected.keys()
    for key, mode in expected.items():
        operation = operations[key]
        security = operation.get("security", [])
        assert ({"HTTPBearer": []} in security) == (mode in {"登录", "可选"}), key
        assert ({} in security) == (mode == "可选"), key
        if mode == "Cookie" or key[0].endswith(("/login", "/password")):
            assert any(
                p["name"] == "X-CSRF-Protection" and p["required"]
                for p in operation["parameters"]
            ), key
