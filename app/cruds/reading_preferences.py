from decimal import Decimal

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.book import Book
from app.models.library_item import LibraryItem, ReadingStatus
from app.models.tag import LibraryItemTag, Tag


async def count_rated_completed_books(db: AsyncSession, user_id: int) -> int:
    statement = select(func.count(LibraryItem.rating)).where(
        LibraryItem.user_id == user_id, LibraryItem.status == ReadingStatus.COMPLETED,
    )
    return (await db.execute(statement)).scalar_one()


async def completed_books(db: AsyncSession, user_id: int) -> list[tuple[int, Decimal | None]]:
    statement = (
        select(Book.yes24_item_id, LibraryItem.rating)
        .join(LibraryItem, LibraryItem.book_id == Book.id)
        .where(LibraryItem.user_id == user_id, LibraryItem.status == ReadingStatus.COMPLETED)
        .order_by(Book.yes24_item_id)
    )
    return [(item_id, rating) for item_id, rating in await db.execute(statement)]


async def completed_tag_groups(
    db: AsyncSession, user_id: int,
) -> list[tuple[int, str, int, int, Decimal | None]]:
    statement = (
        select(
            Tag.id, Tag.name, func.count(), func.count(LibraryItem.rating),
            func.sum(LibraryItem.rating),
        )
        .select_from(LibraryItem)
        .join(LibraryItemTag, and_(
            LibraryItemTag.library_item_id == LibraryItem.id,
            LibraryItemTag.user_id == LibraryItem.user_id,
        ))
        .join(Tag, and_(Tag.id == LibraryItemTag.tag_id, Tag.user_id == LibraryItemTag.user_id))
        .where(LibraryItem.user_id == user_id, LibraryItem.status == ReadingStatus.COMPLETED)
        .group_by(Tag.id, Tag.name)
    )
    return [
        (tag_id, name, count, rated_count, rating_sum)
        for tag_id, name, count, rated_count, rating_sum in await db.execute(statement)
    ]
