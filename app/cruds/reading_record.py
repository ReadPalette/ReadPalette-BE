from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.book import Book
from app.models.library_item import LibraryItem


async def get_owned_item_for_update(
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
        .with_for_update()
        .execution_options(
            populate_existing=True,
        )
    )

    result = await db.execute(statement)

    row = result.one_or_none()

    if row is None:
        return None

    return row[0], row[1]


async def delete_owned_item(
    db: AsyncSession,
    user_id: int,
    item_id: int,
) -> bool:

    statement = (
        delete(LibraryItem)
        .where(
            LibraryItem.id == item_id,
            LibraryItem.user_id == user_id,
        )
    )

    result = await db.execute(statement)

    return result.rowcount == 1