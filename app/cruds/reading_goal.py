from sqlalchemy import select
from sqlalchemy.dialects.mysql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.base import utc_now
from app.models.reading_goal import ReadingGoal


async def get_target_count(db: AsyncSession, user_id: int, year: int) -> int | None:
    statement = select(ReadingGoal.target_count).where(
        ReadingGoal.user_id == user_id,
        ReadingGoal.year == year,
    )
    return await db.scalar(statement)


async def upsert_target_count(
    db: AsyncSession, user_id: int, year: int, target_count: int,
) -> None:
    now = utc_now()
    statement = insert(ReadingGoal).values(
        user_id=user_id,
        year=year,
        target_count=target_count,
        created_at=now,
        updated_at=now,
    )
    await db.execute(statement.on_duplicate_key_update(target_count=target_count, updated_at=now))
