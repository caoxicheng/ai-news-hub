from pydantic import BaseModel, ConfigDict, Field


class CategoryItem(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    id: int = Field(gt=0)
    name: str = Field(min_length=1, max_length=50)
