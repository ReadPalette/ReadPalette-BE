from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.yes24 import Yes24Client
from app.cruds import reading_record as crud
from app.schemas.library import LibraryItemResponse
from app.schemas.reading_review import ReadingReviewUpdate
from app.services.library import (
    build_library_response,
    fetch_optional_metadata,
    library_not_found,
)


async def update_reading_review(
    db: AsyncSession,
    client: Yes24Client,
    user_id: int,
    item_id: int,
    request: ReadingReviewUpdate,
) -> LibraryItemResponse:
    rating = Decimal(str(request.rating)) if request.rating is not None else None
    try:
        row = await crud.get_owned_item_for_update(
            db=db, user_id=user_id, item_id=item_id,
        )
        if row is None:
            raise library_not_found()

        item, book = row
        if item.rating != rating or item.review != request.review:
            item.rating = rating
            item.review = request.review
            await db.flush()

        # Persist both values atomically, then release the DB lock.
        await db.commit()
    except Exception:
        await db.rollback()
        raise

    detail = await fetch_optional_metadata(
        client=client, yes24_item_id=book.yes24_item_id,
    )
    return build_library_response(item=item, book=book, detail=detail)
