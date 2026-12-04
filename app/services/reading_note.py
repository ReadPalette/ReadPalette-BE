from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.yes24 import Yes24Client
from app.core.exceptions import AppException
from app.cruds import reading_note as crud
from app.cruds.reading_session import lock_owned_item
from app.models.book import Book
from app.models.library_item import LibraryItem
from app.models.reading_note import ReadingNote
from app.schemas.reading_note import (
    ReadingNoteCreate,
    ReadingNoteListResponse,
    ReadingNoteResponse,
    ReadingNoteUpdate,
)
from app.services.library import library_not_found
from app.services.reading_record import fetch_required_metadata


def note_not_found() -> AppException:
    return AppException(status_code=404, code="NOT_FOUND", message="독서 메모를 찾을 수 없습니다.")


async def _lock_item(db: AsyncSession, user_id: int, item_id: int) -> LibraryItem:
    item = await lock_owned_item(db, user_id, item_id)
    if item is None:
        raise library_not_found()
    return item


async def _lock_note(db: AsyncSession, user_id: int, item_id: int, note_id: int) -> ReadingNote:
    note = await crud.lock_note(db, user_id, item_id, note_id)
    if note is None:
        raise note_not_found()
    return note


async def _lookup_total_pages(
    db: AsyncSession, client: Yes24Client, book_id: int,
) -> int | None:
    book = await db.get(Book, book_id)
    product_id = book.yes24_item_id
    # Release row locks and discard the old snapshot before calling YES24.
    await db.rollback()
    detail = await fetch_required_metadata(client=client, yes24_item_id=product_id)
    return detail.total_pages


def _validate_page(page: int, total_pages: int | None) -> None:
    if total_pages is not None and page > total_pages:
        raise AppException(
            status_code=422,
            code="VALIDATION_ERROR",
            message=f"메모 페이지는 전체 페이지 수({total_pages})를 초과할 수 없습니다.",
        )


async def list_notes(
    db: AsyncSession, user_id: int, item_id: int, page: int, page_size: int,
) -> ReadingNoteListResponse:
    if not await crud.owns_library_item(db, user_id, item_id):
        raise library_not_found()
    notes, total = await crud.list_notes(db, user_id, item_id, page, page_size)
    return ReadingNoteListResponse(
        items=[ReadingNoteResponse.model_validate(note) for note in notes],
        page=page, page_size=page_size, total_count=total,
        total_pages=(total + page_size - 1) // page_size,
    )


async def create_note(
    db: AsyncSession, client: Yes24Client, user_id: int, item_id: int, request: ReadingNoteCreate,
) -> ReadingNoteResponse:
    try:
        item = await _lock_item(db, user_id, item_id)
        if request.page is not None:
            book_id = item.book_id
            total_pages = await _lookup_total_pages(db, client, book_id)
            item = await _lock_item(db, user_id, item_id)
            if item.book_id != book_id:
                raise library_not_found()
            _validate_page(request.page, total_pages)

        note = ReadingNote(
            library_item_id=item_id, user_id=user_id, text=request.text, page=request.page,
        )
        db.add(note)
        await db.flush()
        response = ReadingNoteResponse.model_validate(note)
        await db.commit()
        return response
    except Exception:
        await db.rollback()
        raise


async def update_note(
    db: AsyncSession, client: Yes24Client, user_id: int, item_id: int, note_id: int,
    request: ReadingNoteUpdate,
) -> ReadingNoteResponse:
    try:
        item = await _lock_item(db, user_id, item_id)
        note = await _lock_note(db, user_id, item_id, note_id)
        if request.page is not None and request.page != note.page:
            book_id = item.book_id
            total_pages = await _lookup_total_pages(db, client, book_id)
            item = await _lock_item(db, user_id, item_id)
            if item.book_id != book_id:
                raise library_not_found()
            note = await _lock_note(db, user_id, item_id, note_id)
            if request.page != note.page:
                _validate_page(request.page, total_pages)

        changed = False
        if request.text is not None and note.text != request.text:
            note.text = request.text
            changed = True
        if "page" in request.model_fields_set and note.page != request.page:
            note.page = request.page
            changed = True
        if changed:
            await db.flush()

        response = ReadingNoteResponse.model_validate(note)
        await db.commit()
        return response
    except Exception:
        await db.rollback()
        raise


async def delete_note(db: AsyncSession, user_id: int, item_id: int, note_id: int) -> None:
    try:
        if not await crud.delete_note(db, user_id, item_id, note_id):
            raise note_not_found()
        await db.commit()
    except Exception:
        await db.rollback()
        raise
