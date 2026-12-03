from datetime import datetime, timezone
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
)

from app.models.library_item import ReadingFormat, ReadingStatus
from app.schemas.book import BookSummary


LibrarySort = Literal[
    "updated_desc",
    "created_desc",
    "finished_desc",
]


class LibraryCreate(BaseModel):
    model_config = ConfigDict(
        extra="forbid"
    )

    yes24_item_id: int = Field(
        gt=0,
        le=2**53 - 1,
        strict=True,
    )

    status: ReadingStatus = (
        ReadingStatus.WANT_TO_READ
    )

    reading_format: ReadingFormat | None = None


class TagSummary(BaseModel):
    id: int
    name: str
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def normalize_created_at(cls, value):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


class LibraryItemResponse(BaseModel):
    id: int

    yes24_item_id: int

    status: ReadingStatus

    reading_format: ReadingFormat | None = None

    current_page: int = Field(ge=0)

    total_pages: int | None = None

    progress_percent: float | None = None

    rating: float | None = None

    review: str | None = None

    started_at: datetime | None = None

    finished_at: datetime | None = None

    created_at: datetime

    updated_at: datetime

    tags: list[TagSummary] = Field(
        default_factory=list
    )

    metadata_status: Literal[
        "AVAILABLE",
        "UNAVAILABLE",
    ]

    book: BookSummary | None = None

    @field_validator(
        "started_at",
        "finished_at",
        "created_at",
        "updated_at",
    )
    @classmethod
    def normalize_datetime(cls, value):
        if value is None:
            return None

        if value.tzinfo is None:
            return value.replace(
                tzinfo=timezone.utc
            )

        return value.astimezone(
            timezone.utc
        )


class LibraryListResponse(BaseModel):
    items: list[LibraryItemResponse]

    page: int = Field(ge=1)

    page_size: int = Field(
        ge=1,
        le=50,
    )

    total_count: int = Field(ge=0)

    total_pages: int = Field(ge=0)