from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.reading_dates import daily_buckets, monthly_buckets, today_kst
from app.cruds import reading_statistics as crud
from app.schemas.reading_statistics import DailyCount, MonthlyCount, MonthlyStats, YearlyStats, ReadingSummary, StatusCounts


async def monthly(db: AsyncSession, user_id: int, year: int | None, month: int | None) -> MonthlyStats:
    today = today_kst()
    year = today.year if year is None else year
    month = today.month if month is None else month
    counts = await crud.count_buckets(db=db, user_id=user_id, buckets=daily_buckets(year, month))
    return MonthlyStats(year=year, month=month, completed_count=sum(counts),
                        daily_counts=[DailyCount(date=date(year, month, i), count=n) for i, n in enumerate(counts, 1)])


async def yearly(db: AsyncSession, user_id: int, year: int | None) -> YearlyStats:
    year = today_kst().year if year is None else year
    counts = await crud.count_buckets(db=db, user_id=user_id, buckets=monthly_buckets(year))
    return YearlyStats(year=year, completed_count=sum(counts),
                       monthly_counts=[MonthlyCount(month=i, count=n) for i, n in enumerate(counts, 1)])


async def summary(db: AsyncSession, user_id: int) -> ReadingSummary:
    counts, rated, avg = await crud.summarize(db=db, user_id=user_id)
    rounded = float(Decimal(str(avg)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)) if avg is not None else None
    return ReadingSummary(status_counts=StatusCounts(**counts), rated_count=rated, avg_rating=rounded)
