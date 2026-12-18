from sqlalchemy import ForeignKey, Index, String, Text
from sqlalchemy.dialects.mysql import JSON
from sqlalchemy.orm import Mapped, mapped_column

from .base import TABLE_OPTIONS, Base, BigId, CreatedAt, UInt, UpdatedAt


class Chat(Base):
    __tablename__ = "chats"
    id: Mapped[BigId] = mapped_column(primary_key=True)
    user_id: Mapped[BigId] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE", onupdate="RESTRICT")
    )
    title: Mapped[str] = mapped_column(String(80))
    turns: Mapped[UInt]
    updated_at: Mapped[UpdatedAt] = mapped_column()
    __table_args__ = (
        Index("idx_chat_owner", user_id, updated_at.desc(), id.desc()),
        TABLE_OPTIONS,
    )


class ChatMessage(Base):
    """一个完整问答对作为一条记录，断流不留下半轮对话。"""

    __tablename__ = "chat_messages"
    chat_id: Mapped[BigId] = mapped_column(
        ForeignKey("chats.id", ondelete="CASCADE", onupdate="RESTRICT"),
        primary_key=True,
        autoincrement=False,
    )
    turn: Mapped[UInt] = mapped_column(primary_key=True, autoincrement=False)
    question: Mapped[str] = mapped_column(String(500))
    answer: Mapped[str] = mapped_column(Text)
    sources: Mapped[list[dict]] = mapped_column(JSON)
    created_at: Mapped[CreatedAt]
    __table_args__ = (TABLE_OPTIONS,)


class ChatPreference(Base):
    """仅保存账号主动指定的称呼。"""

    __tablename__ = "chat_preferences"
    user_id: Mapped[BigId] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE", onupdate="RESTRICT"),
        primary_key=True,
        autoincrement=False,
    )
    assistant_name: Mapped[str | None] = mapped_column(String(24))
    user_name: Mapped[str | None] = mapped_column(String(24))
    updated_at: Mapped[UpdatedAt]
    __table_args__ = (TABLE_OPTIONS,)
