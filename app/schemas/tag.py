from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from app.schemas.library import TagSummary


TagId = Annotated[int, Field(strict=True, gt=0, le=2**53 - 1)]
TagName = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=50)]


class TagCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: TagName


class TagListResponse(BaseModel):
    items: list[TagSummary]


class LibraryTagsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tag_ids: list[TagId] = Field(max_length=20)

    @field_validator("tag_ids")
    @classmethod
    def unique_ids(cls, value):
        if len(value) != len(set(value)):
            raise ValueError("태그 ID는 중복될 수 없습니다.")
        return value
