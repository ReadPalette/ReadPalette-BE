from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.reading_dates import period_bounds, today_kst
from app.cruds import reading_goal as crud
from app.cruds.reading_statistics import count_buckets
from app.schemas.reading_goal import YearlyReadingGoal


async def _goal_response(
    db: AsyncSession, user_id: int, year: int, target_count: int | None,
) -> YearlyReadingGoal:
    completed_count, = await count_buckets(db=db, user_id=user_id, buckets=[period_bounds(year)])
    achievement_percent = None
    if target_count is not None:
        percent = Decimal(completed_count) * 100 / target_count
        achievement_percent = float(percent.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))

    return YearlyReadingGoal(
        year=year,
        target_count=target_count,
        completed_count=completed_count,
        achievement_percent=achievement_percent,
    )


async def get_yearly(db: AsyncSession, user_id: int, year: int | None) -> YearlyReadingGoal:
    year = today_kst().year if year is None else year
    target_count = await crud.get_target_count(db=db, user_id=user_id, year=year)
    return await _goal_response(db, user_id, year, target_count)


async def put_yearly(
    db: AsyncSession, user_id: int, year: int, target_count: int,
) -> YearlyReadingGoal:
    await crud.upsert_target_count(db=db, user_id=user_id, year=year, target_count=target_count)
    response = await _goal_response(db, user_id, year, target_count)
    await db.commit()
    return response
