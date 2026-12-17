from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text, text
from sqlalchemy.dialects.mysql import TINYINT
from sqlalchemy.orm import Mapped, mapped_column

from .base import TABLE_OPTIONS, Base, BigId, CreatedAt, Flag, UInt, UpdatedAt


class User(Base):
    __tablename__ = "users"

    id: Mapped[BigId] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(50))
    password_hash: Mapped[str] = mapped_column(String(255))
    nickname: Mapped[str] = mapped_column(String(50))
    avatar: Mapped[str | None] = mapped_column(String(255))
    email: Mapped[str | None] = mapped_column(String(255))
    phone: Mapped[str | None] = mapped_column(String(20))
    status: Mapped[Flag]
    auth_version: Mapped[UInt] = mapped_column(server_default=text("1"))
    last_login_at: Mapped[datetime | None]
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]

    __table_args__ = (
        Index("uk_users_username", username, unique=True),
        Index("uk_users_email", email, unique=True),
        Index("uk_users_phone", phone, unique=True),
        CheckConstraint("status IN (0, 1)", name="ck_users_status"),
        TABLE_OPTIONS,
    )


class UserSettings(Base):
    __tablename__ = "user_settings"

    user_id: Mapped[BigId] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE", onupdate="RESTRICT"),
        primary_key=True,
        autoincrement=False,
    )
    notification_enabled: Mapped[Flag]
    history_enabled: Mapped[Flag]
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]

    __table_args__ = (
        CheckConstraint(
            "notification_enabled IN (0, 1)", name="ck_settings_notification"
        ),
        CheckConstraint("history_enabled IN (0, 1)", name="ck_settings_history"),
        TABLE_OPTIONS,
    )


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[BigId] = mapped_column(primary_key=True)
    user_id: Mapped[BigId] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE", onupdate="RESTRICT")
    )
    type: Mapped[int] = mapped_column(TINYINT(unsigned=True))
    title: Mapped[str] = mapped_column(String(100))
    content: Mapped[str] = mapped_column(Text)
    read_at: Mapped[datetime | None] = mapped_column()
    created_at: Mapped[CreatedAt] = mapped_column()

    __table_args__ = (
        CheckConstraint("type IN (1, 2, 3)", name="ck_notifications_type"),
        Index("idx_notifications_user_created", user_id, created_at.desc(), id.desc()),
        Index("idx_notifications_user_read", user_id, read_at),
        TABLE_OPTIONS,
    )
