from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.auth import BasicUser


class AvatarResponse(BaseModel):
    avatar: str


class UserProfile(BasicUser):
    email: str | None
    phone: str | None
    created_at: datetime
    last_login_at: datetime | None


class ProfileUpdate(BaseModel):
    model_config = ConfigDict(
        extra="forbid", str_strip_whitespace=True, hide_input_in_errors=True
    )

    nickname: str = Field(
        strict=True,
        min_length=1,
        max_length=30,
        description="去除首尾空白后 1～30 个字符，允许重名",
        examples=["掘金读者"],
    )
