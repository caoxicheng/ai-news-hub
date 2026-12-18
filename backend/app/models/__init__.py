"""统一导入模型，确保 Base.metadata 包含完整的表定义。"""

from .activity import BrowsingHistory, Favorite
from .base import Base
from .chat import Chat, ChatMessage, ChatPreference
from .news import Category, News
from .user import Notification, User, UserSettings

__all__ = [
    "Base",
    "BrowsingHistory",
    "Category",
    "Chat",
    "ChatMessage",
    "ChatPreference",
    "Favorite",
    "News",
    "Notification",
    "User",
    "UserSettings",
]
