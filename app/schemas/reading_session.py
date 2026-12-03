from datetime import date, datetime, timezone
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ReadingSessionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: UUID
    pages_read: int = Field(strict=True, ge=1, le=2000)


class ReadingSessionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    library_item_id: int
    request_id: UUID
    reading_date: date
    pages_read: int
    current_page_after: int
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def normalize_datetime(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
