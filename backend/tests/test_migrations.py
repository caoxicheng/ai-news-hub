"""只生成 SQL，不对测试库或开发库执行 DDL。"""

import subprocess
import sys
from pathlib import Path


def render_sql(direction: str, revisions: str) -> str:
    return subprocess.check_output(
        [sys.executable, "-m", "alembic", direction, revisions, "--sql"],
        cwd=Path(__file__).resolve().parents[1],
        text=True,
    )


def test_initial_upgrade_sql():
    sql = render_sql("upgrade", "0001")
    assert sql.count("CREATE TABLE ") == 8
    assert sql.count("FOREIGN KEY") == 7
    assert sql.count("CREATE UNIQUE INDEX") == 6
    assert sql.count("CREATE INDEX") == 8
    assert sql.count("CHECK (") == 7
    assert "DROP " not in sql
    assert "INSERT INTO alembic_version" in sql


def test_initial_downgrade_order():
    sql = render_sql("downgrade", "0001:base")
    assert "DROP INDEX" not in sql
    for child in ("favorites", "browsing_history"):
        assert sql.index(f"DROP TABLE {child};") < sql.index("DROP TABLE news;")
    for child in ("favorites", "browsing_history", "notifications", "user_settings"):
        assert sql.index(f"DROP TABLE {child};") < sql.index("DROP TABLE users;")
    assert sql.index("DROP TABLE news;") < sql.index("DROP TABLE categories;")
