from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.library_item import LibraryItem
from app.models.reading_note import ReadingNote


async def owns_library_item(db: AsyncSession, user_id: int, item_id: int) -> bool:
    statement = select(LibraryItem.id).where(
        LibraryItem.id == item_id, LibraryItem.user_id == user_id,
    )
    return await db.scalar(statement) is not None


async def list_notes(
    db: AsyncSession, user_id: int, item_id: int, page: int, page_size: int,
) -> tuple[list[ReadingNote], int]:
    filters = (ReadingNote.library_item_id == item_id, ReadingNote.user_id == user_id)
    total_count = await db.scalar(select(func.count()).select_from(ReadingNote).where(*filters))
    offset = (page - 1) * page_size
    if offset >= total_count:
        return [], total_count
    statement = (
        select(ReadingNote).where(*filters)
        .order_by(ReadingNote.created_at.desc(), ReadingNote.id.desc())
        .offset(offset).limit(page_size)
    )
    return list(await db.scalars(statement)), total_count


async def lock_note(
    db: AsyncSession, user_id: int, item_id: int, note_id: int,
) -> ReadingNote | None:
    statement = (
        select(ReadingNote)
        .where(ReadingNote.id == note_id, ReadingNote.library_item_id == item_id,
               ReadingNote.user_id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return await db.scalar(statement)


async def delete_note(db: AsyncSession, user_id: int, item_id: int, note_id: int) -> bool:
    statement = delete(ReadingNote).where(
        ReadingNote.id == note_id, ReadingNote.library_item_id == item_id,
        ReadingNote.user_id == user_id,
    )
    result = await db.execute(statement)
    return result.rowcount > 0
