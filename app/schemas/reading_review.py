from pydantic import BaseModel, ConfigDict, Field, field_validator


ALLOWED_RATINGS = frozenset(n / 2 for n in range(1, 11))


class ReadingReviewUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rating: float | None = Field(..., ge=0.5, le=5.0, multiple_of=0.5,
                                 allow_inf_nan=False, strict=True)
    review: str | None = Field(..., max_length=2000, strict=True)

    @field_validator("rating", mode="before")
    @classmethod
    def validate_rating(cls, value):
        if value is None:
            return None
        # Reject bool, numeric strings, non-finite values and off-step ratings
        # before Pydantic can coerce them into floats.
        if type(value) not in (int, float) or value not in ALLOWED_RATINGS:
            raise ValueError("별점은 0.5~5.0점, 0.5점 단위로 입력해 주세요.")
        return value
