from datetime import datetime, timezone
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator
from pydantic.json_schema import SkipJsonSchema


NoteText = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=1000)]
NotePage = Annotated[int, Field(strict=True, ge=1, le=2**32 - 1)]


class ReadingNoteCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: NoteText
    page: NotePage | None = None


class ReadingNoteUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: NoteText | SkipJsonSchema[None] = None
    page: NotePage | None = None

    @field_validator("text")
    @classmethod
    def validate_text(cls, value: str | None) -> str:
        if value is None:
            raise ValueError("메모 내용은 null일 수 없습니다.")
        return value

    @model_validator(mode="after")
    def require_field(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("수정할 항목이 필요합니다.")
        return self


class ReadingNoteResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    library_item_id: int
    text: str
    page: int | None
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at")
    @classmethod
    def normalize_datetime(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


class ReadingNoteListResponse(BaseModel):
    items: list[ReadingNoteResponse]
    page: int
    page_size: int
    total_count: int
    total_pages: int
