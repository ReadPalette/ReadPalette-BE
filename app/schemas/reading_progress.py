from pydantic import BaseModel, ConfigDict, Field


class ReadingProgressUpdate(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )

    current_page: int = Field(
        ...,
        strict=True,
        ge=0,
        le=2**32 - 1,
        description="현재까지 읽은 누적 페이지",
    )