from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.dialects.mysql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.book import Book
from app.models.library_item import (
    LibraryItem,
    ReadingStatus,
    ReadingFormat,
)
from app.models.tag import LibraryItemTag
from app.schemas.library import LibrarySort


async def upsert_book(
    db: AsyncSession,
    yes24_item_id: int,
    isbn13: str | None,
) -> Book:

    statement = insert(Book).values(
        yes24_item_id=yes24_item_id,
        isbn13=isbn13,
    )

    statement = statement.on_duplicate_key_update(
        id=Book.id,
    )

    await db.execute(statement)

    result = await db.execute(
        select(Book)
        .where(
            Book.yes24_item_id == yes24_item_id
        )
        .with_for_update()
    )

    return result.scalar_one()


async def find_duplicate(
    db: AsyncSession,
    user_id: int,
    yes24_item_id: int,
) -> int | None:

    statement = (
        select(LibraryItem.id)
        .join(
            Book,
            LibraryItem.book_id == Book.id,
        )
        .where(
            LibraryItem.user_id == user_id,
            Book.yes24_item_id == yes24_item_id,
        )
    )

    return await db.scalar(statement)


async def create_library_item(
    db: AsyncSession,
    user_id: int,
    book_id: int,
    status: ReadingStatus,
    current_page: int,
    started_at: datetime | None,
    finished_at: datetime | None,
    reading_format: ReadingFormat | None = None,
) -> LibraryItem:

    item = LibraryItem(
        user_id=user_id,
        book_id=book_id,
        status=status,
        reading_format=reading_format,
        tags=[],
        current_page=current_page,
        started_at=started_at,
        finished_at=finished_at,
    )

    db.add(item)

    await db.flush()

    return item


async def get_owned_item(
    db: AsyncSession,
    user_id: int,
    item_id: int,
) -> tuple[LibraryItem, Book] | None:

    statement = (
        select(LibraryItem, Book)
        .options(selectinload(LibraryItem.tags))
        .join(
            Book,
            LibraryItem.book_id == Book.id,
        )
        .where(
            LibraryItem.id == item_id,
            LibraryItem.user_id == user_id,
        )
    )

    result = await db.execute(statement)

    row = result.one_or_none()

    if row is None:
        return None

    return row[0], row[1]


async def list_owned_items(
    db: AsyncSession,
    user_id: int,
    status: ReadingStatus | None,
    page: int,
    page_size: int,
    sort: LibrarySort,
    tag_id: int | None = None,
    finished_range: tuple[datetime, datetime] | None = None,
) -> tuple[list[tuple[LibraryItem, Book]], int]:

    filters = [
        LibraryItem.user_id == user_id
    ]

    if status is not None:
        filters.append(
            LibraryItem.status == status
        )

    if tag_id is not None:
        filters.append(select(1).where(
            LibraryItemTag.library_item_id == LibraryItem.id,
            LibraryItemTag.user_id == LibraryItem.user_id,
            LibraryItemTag.tag_id == tag_id,
        ).exists())

    if finished_range is not None:
        start, end = finished_range
        filters.extend([LibraryItem.status == ReadingStatus.COMPLETED,
                        LibraryItem.finished_at >= start, LibraryItem.finished_at < end])

    count_statement = (
        select(func.count())
        .select_from(LibraryItem)
        .where(*filters)
    )

    total_count = (
        await db.scalar(count_statement)
    ) or 0

    offset = (page - 1) * page_size

    if offset >= total_count:
        return [], total_count

    sort_columns = {
        "updated_desc": LibraryItem.updated_at,
        "created_desc": LibraryItem.created_at,
        "finished_desc": LibraryItem.finished_at,
    }

    statement = (
        select(LibraryItem, Book)
        .options(selectinload(LibraryItem.tags))
        .join(
            Book,
            LibraryItem.book_id == Book.id,
        )
        .where(*filters)
        .order_by(
            sort_columns[sort].desc(),
            LibraryItem.id.desc(),
        )
        .offset(offset)
        .limit(page_size)
    )

    result = await db.execute(statement)

    rows = [
        (row[0], row[1])
        for row in result.all()
    ]

    return rows, total_count