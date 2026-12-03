from datetime import datetime
from decimal import Decimal

from sqlalchemy import and_, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.library_item import LibraryItem, ReadingStatus


async def count_buckets(db: AsyncSession, user_id: int, buckets: list[tuple[datetime, datetime]]) -> list[int]:
    # One indexed UTC range query, with conditional counts for each bucket.
    # No database timezone tables or external metadata are needed.
    columns = [func.count(case((and_(LibraryItem.finished_at >= start,
                                    LibraryItem.finished_at < end), 1)))
               for start, end in buckets]
    statement = select(*columns).where(
        LibraryItem.user_id == user_id,
        LibraryItem.status == ReadingStatus.COMPLETED,
        LibraryItem.finished_at >= buckets[0][0],
        LibraryItem.finished_at < buckets[-1][1],
    )
    row = (await db.execute(statement)).one()
    return [int(value) for value in row]


async def summarize(db: AsyncSession, user_id: int) -> tuple[dict[str, int], int, Decimal | None]:
    columns = [func.count(case((LibraryItem.status == status, 1))) for status in ReadingStatus]
    statement = select(*columns, func.count(LibraryItem.rating), func.avg(LibraryItem.rating)).where(
        LibraryItem.user_id == user_id,
    )
    row = (await db.execute(statement)).one()
    counts = {status.value: int(row[i]) for i, status in enumerate(ReadingStatus)}
    return counts, int(row[3]), row[4]
