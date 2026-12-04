from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.book import Book
from app.models.library_item import LibraryItem


async def library_product_ids(db: AsyncSession, user_id: int) -> set[int]:
    statement = (
        select(Book.yes24_item_id)
        .join(LibraryItem, LibraryItem.book_id == Book.id)
        .where(LibraryItem.user_id == user_id)
    )
    return set(await db.scalars(statement))
