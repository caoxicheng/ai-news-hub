"""列表游标的通用编码与严格校验。"""

import base64
import re
from datetime import datetime
from typing import Self

from pydantic import BaseModel, ConfigDict, Field

from app.core.errors import BusinessError, Error

UTC_SECONDS = "%Y-%m-%dT%H:%M:%SZ"
UTC_MICROSECONDS = "%Y-%m-%dT%H:%M:%S.%fZ"


class Cursor(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    id: int = Field(gt=0, le=2**64 - 1)

    def encode(self) -> str:
        return (
            base64.urlsafe_b64encode(self.model_dump_json().encode())
            .decode()
            .rstrip("=")
        )

    @classmethod
    def decode(cls, token: str) -> Self:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,1024}", token):
            raise BusinessError(Error.INVALID_CURSOR)
        try:
            raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
            return cls.model_validate_json(raw)
        except ValueError:
            raise BusinessError(Error.INVALID_CURSOR) from None

    def position(
        self, value: str, time_format: str = UTC_SECONDS
    ) -> tuple[datetime, int]:
        try:
            timestamp = datetime.strptime(value, time_format)
        except ValueError:
            raise BusinessError(Error.INVALID_CURSOR) from None
        if timestamp.year < 1000 or timestamp.strftime(time_format) != value:
            raise BusinessError(Error.INVALID_CURSOR)
        return timestamp, self.id
