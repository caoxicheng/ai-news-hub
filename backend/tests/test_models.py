"""离线验证 MySQL 表定义，不执行建表操作。"""

from sqlalchemy.dialects import mysql
from sqlalchemy.schema import CreateIndex, CreateTable

from app.models import Base


def test_mysql_tables():
    tables = Base.metadata.sorted_tables
    assert {table.name: len(table.columns) for table in tables} == {
        "users": 12,
        "chats": 5,
        "chat_preferences": 4,
        "chat_messages": 6,
        "user_settings": 5,
        "notifications": 7,
        "categories": 6,
        "news": 12,
        "favorites": 4,
        "browsing_history": 6,
    }
    for table in tables:
        ddl = str(CreateTable(table).compile(dialect=mysql.dialect()))
        assert "ENGINE=InnoDB" in ddl
        assert "utf8mb4_0900_ai_ci" in ddl
        if table.name == "chat_messages":
            assert "PRIMARY KEY (chat_id, turn)" in ddl
            assert "AUTO_INCREMENT" not in ddl
        elif table.name in ("user_settings", "chat_preferences"):
            assert "PRIMARY KEY (user_id)" in ddl
            assert "AUTO_INCREMENT" not in ddl
        else:
            assert "PRIMARY KEY (id)" in ddl
            assert "AUTO_INCREMENT" in ddl
        if "updated_at" in table.c:
            assert "DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP" in ddl
        if table.name == "browsing_history":
            assert ddl.count("DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)") == 2
            assert "CHECK (view_count >= 1)" in ddl
        if table.name == "news":
            assert "cover_images JSON NOT NULL" in ddl
            assert "content MEDIUMTEXT NOT NULL" in ddl


def test_foreign_keys():
    keys = [fk for table in Base.metadata.tables.values() for fk in table.foreign_keys]
    assert len(keys) == 10
    for fk in keys:
        assert fk.onupdate == "RESTRICT"
        assert fk.ondelete == (
            "RESTRICT" if fk.column.table.name == "categories" else "CASCADE"
        )
        assert fk.column.primary_key
        assert fk.parent.type.compile(
            dialect=mysql.dialect()
        ) == fk.column.type.compile(dialect=mysql.dialect())


def test_unique_and_pagination_indexes():
    indexes = {
        index.name: str(CreateIndex(index).compile(dialect=mysql.dialect()))
        for table in Base.metadata.tables.values()
        for index in table.indexes
    }
    assert len(indexes) == 15
    assert indexes["idx_chat_owner"].endswith("(user_id, updated_at DESC, id DESC)")
    assert sum("UNIQUE INDEX" in sql for sql in indexes.values()) == 6
    for name in ("uk_favorites_user_news", "uk_history_user_news"):
        assert "UNIQUE INDEX" in indexes[name]
        assert indexes[name].endswith("(user_id, news_id)")
    assert indexes["idx_news_category_status_publish"].endswith(
        "(category_id, status, published_at DESC, id DESC)"
    )
    assert indexes["idx_history_user_viewed"].endswith(
        "(user_id, last_viewed_at DESC, id DESC)"
    )
