from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator
from pydantic_core import PydanticCustomError

Username = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_]{4,20}$", strict=True)]


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    username: Username = Field(
        description="4～20 位英文字母、数字或下划线，统一保存为小写",
        examples=["reader_01"],
    )
    password: SecretStr = Field(min_length=1, max_length=128)

    @field_validator("username")
    @classmethod
    def normalize_username(cls, value: str) -> str:
        return value.lower()


def check_password(value: SecretStr) -> SecretStr:
    # 仅用规范化副本检查弱密码，哈希时保留原始字符和空格。
    candidate = value.get_secret_value().strip().casefold()
    common = {
        "password1234567",
        "password12345678",
        "password123456789",
        "qwertyuiopasdfghjkl",
        "qwerty123456789",
        "iloveyou123456789",
    }
    if (
        not candidate
        or candidate in common
        or candidate in "1234567890" * 14
        or candidate in "abcdefghijklmnopqrstuvwxyz" * 5
        or candidate in (candidate + candidate)[1:-1]
    ):
        raise PydanticCustomError("weak_password", "请更换常见或重复的弱密码")
    return value


NewPassword = Annotated[
    SecretStr,
    Field(min_length=15, max_length=128, description="15～128 个字符，保留中文和空格"),
]


class RegisterRequest(LoginRequest):
    password: NewPassword
    _validate_password = field_validator("password")(check_password)


class PasswordChange(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    old_password: SecretStr = Field(min_length=1, max_length=128)
    new_password: NewPassword
    _validate_password = field_validator("new_password")(check_password)


class BasicUser(BaseModel):
    id: str
    username: str
    nickname: str
    avatar: str | None


class RegisteredUser(BasicUser):
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str = Field(repr=False)
    token_type: Literal["Bearer"] = "Bearer"
    expires_in: int
    user: BasicUser
