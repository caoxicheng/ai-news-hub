from typing import Self

from pydantic import BaseModel, ConfigDict, model_validator


class SettingsResponse(BaseModel):
    notification_enabled: bool
    history_enabled: bool


class SettingsUpdate(BaseModel):
    model_config = ConfigDict(
        strict=True, extra="forbid", json_schema_extra={"minProperties": 1}
    )

    # 未提交的字段只用于模型初始化，持久化时通过 exclude_unset 排除。
    notification_enabled: bool = True
    history_enabled: bool = True

    @model_validator(mode="after")
    def require_change(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("请至少提交一个设置项")
        return self
