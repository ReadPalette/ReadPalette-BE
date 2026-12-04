from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.reading_dates import daily_buckets, monthly_buckets, today_kst
from app.cruds import reading_statistics as crud
from app.schemas.reading_statistics import (
    DailyCount,
    DailyPages,
    MonthlyCount,
    MonthlyStats,
    ReadingActivity,
    ReadingSummary,
    StatusCounts,
    YearlyStats,
)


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


async def activity(db: AsyncSession, user_id: int) -> ReadingActivity:
    today = today_kst()
    one_day = timedelta(days=1)
    first_day = today - 13 * one_day
    recent_pages: dict[date, int] = {}
    total_pages = 0
    previous_day = None
    streak = 0
    longest_streak = 0

    for day, pages in await crud.daily_activity(db=db, user_id=user_id, as_of=today):
        total_pages += pages
        if day >= first_day:
            recent_pages[day] = pages
        streak = streak + 1 if previous_day == day - one_day else 1
        longest_streak = max(longest_streak, streak)
        previous_day = day

    return ReadingActivity(
        as_of=today,
        today_pages=recent_pages.get(today, 0),
        today_logged=today in recent_pages,
        total_pages_read=total_pages,
        streak=streak if previous_day in (today, today - one_day) else 0,
        longest_streak=longest_streak,
        pages_last_14=[
            DailyPages(date=day, pages=recent_pages.get(day, 0))
            for day in (first_day + offset * one_day for offset in range(14))
        ],
    )
