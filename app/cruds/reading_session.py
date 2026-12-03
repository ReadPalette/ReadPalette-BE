from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.library_item import LibraryItem
from app.models.reading_session import ReadingSession


async def find_session(
    db: AsyncSession, user_id: int, request_id: str,
) -> ReadingSession | None:
    statement = select(ReadingSession).where(
        ReadingSession.user_id == user_id,
        ReadingSession.request_id == request_id,
    )
    return await db.scalar(statement)


async def lock_owned_item(
    db: AsyncSession, user_id: int, item_id: int,
) -> LibraryItem | None:
    # Book 행까지 잠그지 않고 해당 사용자의 서재 기록만 잠근다.
    statement = (
        select(LibraryItem)
        .where(
            LibraryItem.id == item_id,
            LibraryItem.user_id == user_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return await db.scalar(statement)


async def create_session(
    db: AsyncSession,
    *,
    user_id: int,
    item_id: int,
    request_id: str,
    reading_date: date,
    pages_read: int,
    current_page_after: int,
    created_at: datetime,
) -> ReadingSession:
    record = ReadingSession(
        user_id=user_id,
        library_item_id=item_id,
        request_id=request_id,
        reading_date=reading_date,
        pages_read=pages_read,
        current_page_after=current_page_after,
        created_at=created_at,
    )
    db.add(record)
    # 같은 transaction에서 변경한 LibraryItem도 함께 flush된다.
    await db.flush()
    return record
