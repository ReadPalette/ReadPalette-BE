from datetime import date
from typing import Literal

from pydantic import BaseModel, Field


class DailyCount(BaseModel):
    date: date
    count: int = Field(ge=0)


class MonthlyCount(BaseModel):
    month: int = Field(ge=1, le=12)
    count: int = Field(ge=0)


class MonthlyStats(BaseModel):
    year: int
    month: int
    timezone: Literal["Asia/Seoul"] = "Asia/Seoul"
    completed_count: int = Field(ge=0)
    daily_counts: list[DailyCount]


class YearlyStats(BaseModel):
    year: int
    timezone: Literal["Asia/Seoul"] = "Asia/Seoul"
    completed_count: int = Field(ge=0)
    monthly_counts: list[MonthlyCount]


class StatusCounts(BaseModel):
    WANT_TO_READ: int = Field(ge=0)
    READING: int = Field(ge=0)
    COMPLETED: int = Field(ge=0)


class ReadingSummary(BaseModel):
    status_counts: StatusCounts
    rated_count: int = Field(ge=0)
    avg_rating: float | None = Field(ge=0.5, le=5.0)
