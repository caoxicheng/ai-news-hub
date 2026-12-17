from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, text
from sqlalchemy.dialects.mysql import JSON, MEDIUMTEXT
from sqlalchemy.orm import Mapped, mapped_column

from .base import TABLE_OPTIONS, Base, BigId, CreatedAt, Flag, UInt, UpdatedAt


class Category(Base):
    __tablename__ = "categories"

    id: Mapped[UInt] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50))
    sort_order: Mapped[UInt] = mapped_column(server_default=text("0"))
    is_enabled: Mapped[Flag]
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]

    __table_args__ = (
        Index("uk_categories_name", name, unique=True),
        CheckConstraint("is_enabled IN (0, 1)", name="ck_categories_enabled"),
        TABLE_OPTIONS,
    )


class News(Base):
    __tablename__ = "news"

    id: Mapped[BigId] = mapped_column(primary_key=True)
    category_id: Mapped[UInt] = mapped_column(
        ForeignKey("categories.id", ondelete="RESTRICT", onupdate="RESTRICT")
    )
    title: Mapped[str] = mapped_column(String(255))
    summary: Mapped[str | None] = mapped_column(String(500))
    content: Mapped[str] = mapped_column(MEDIUMTEXT)
    cover_images: Mapped[list[str]] = mapped_column(JSON(none_as_null=True))
    source: Mapped[str] = mapped_column(String(100))
    view_count: Mapped[UInt] = mapped_column(server_default=text("0"))
    status: Mapped[Flag] = mapped_column()
    published_at: Mapped[datetime] = mapped_column()
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]

    __table_args__ = (
        CheckConstraint("status IN (0, 1)", name="ck_news_status"),
        Index(
            "idx_news_category_status_publish",
            category_id,
            status,
            published_at.desc(),
            id.desc(),
        ),
        Index("idx_news_status_publish", status, published_at.desc(), id.desc()),
        TABLE_OPTIONS,
    )
