from datetime import date
from typing import Literal

from pydantic import BaseModel, Field


class BookSummary(BaseModel):
    yes24_item_id: int = Field(gt=0)

    isbn13: str | None = None

    title: str

    author: str | None = None

    publisher: str | None = None

    published_date: date | None = None

    category_name: str | None = None

    cover_url: str | None = None

    product_url: str

    source: Literal["YES24"] = "YES24"


class BookDetail(BookSummary):
    subtitle: str | None = None

    total_pages: int | None = Field(
        default=None,
        gt=0,
    )

    external_rating: float | None = Field(
        default=None,
        allow_inf_nan=False,
    )

    description: str | None = None

    table_of_contents: str | None = None

    ebook_id: int | None = Field(
        default=None,
        gt=0,
    )


class BookSearchResponse(BaseModel):
    items: list[BookSummary]

    page: int = Field(ge=1)

    page_size: int = Field(
        ge=1,
        le=50,
    )

    total_count: int = Field(ge=0)

    total_pages: int = Field(ge=0)