from pydantic import BaseModel, ConfigDict, Field


class ReadingGoalUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_count: int = Field(strict=True, ge=1, le=365)


class YearlyReadingGoal(BaseModel):
    year: int
    target_count: int | None
    completed_count: int
    achievement_percent: float | None
