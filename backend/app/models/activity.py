from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, text
from sqlalchemy.dialects.mysql import DATETIME
from sqlalchemy.orm import Mapped, mapped_column

from .base import TABLE_OPTIONS, Base, BigId, CreatedAt, UInt


class Favorite(Base):
    __tablename__ = "favorites"

    id: Mapped[BigId] = mapped_column(primary_key=True)
    user_id: Mapped[BigId] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE", onupdate="RESTRICT")
    )
    news_id: Mapped[BigId] = mapped_column(
        ForeignKey("news.id", ondelete="CASCADE", onupdate="RESTRICT")
    )
    created_at: Mapped[CreatedAt] = mapped_column()

    __table_args__ = (
        Index("uk_favorites_user_news", user_id, news_id, unique=True),
        Index("idx_favorites_user_created", user_id, created_at.desc(), id.desc()),
        Index("idx_favorites_news_id", news_id),
        TABLE_OPTIONS,
    )


class BrowsingHistory(Base):
    __tablename__ = "browsing_history"

    id: Mapped[BigId] = mapped_column(primary_key=True)
    user_id: Mapped[BigId] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE", onupdate="RESTRICT")
    )
    news_id: Mapped[BigId] = mapped_column(
        ForeignKey("news.id", ondelete="CASCADE", onupdate="RESTRICT")
    )
    view_count: Mapped[UInt] = mapped_column(server_default=text("1"))
    last_viewed_at: Mapped[datetime] = mapped_column(
        DATETIME(fsp=6), server_default=text("CURRENT_TIMESTAMP(6)")
    )
    created_at: Mapped[datetime] = mapped_column(
        DATETIME(fsp=6), server_default=text("CURRENT_TIMESTAMP(6)")
    )

    __table_args__ = (
        CheckConstraint("view_count >= 1", name="ck_history_view_count"),
        Index("uk_history_user_news", user_id, news_id, unique=True),
        Index("idx_history_user_viewed", user_id, last_viewed_at.desc(), id.desc()),
        Index("idx_history_news_id", news_id),
        TABLE_OPTIONS,
    )
