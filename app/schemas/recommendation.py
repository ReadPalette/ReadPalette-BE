from typing import Literal

from pydantic import BaseModel, Field, computed_field

from app.schemas.book import BookSummary


class RecommendationItem(BaseModel):
    book: BookSummary
    reasons: list[str] = Field(min_length=1)
    score: float | None = Field(ge=0, le=100)

    @computed_field
    @property
    def reason(self) -> str:
        return self.reasons[0]


class Recommendations(BaseModel):
    strategy: Literal["PREFERENCE", "POPULAR"]
    partial: bool
    items: list[RecommendationItem]
