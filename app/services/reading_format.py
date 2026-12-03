from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.yes24 import Yes24Client
from app.cruds import reading_record as crud
from app.schemas.library import LibraryItemResponse
from app.schemas.reading_format import ReadingFormatUpdate
from app.services.library import (
    build_library_response,
    fetch_optional_metadata,
    library_not_found,
)


async def update_reading_format(
    db: AsyncSession,
    client: Yes24Client,
    user_id: int,
    item_id: int,
    request: ReadingFormatUpdate,
) -> LibraryItemResponse:
    try:
        row = await crud.get_owned_item_for_update(
            db=db, user_id=user_id, item_id=item_id,
        )
        if row is None:
            raise library_not_found()

        item, book = row
        if item.reading_format != request.reading_format:
            item.reading_format = request.reading_format
            await db.flush()

        # 저장 및 잠금 해제 후 외부 API를 조회한다.
        # get_db의 expire_on_commit=False로 ORM 값은 유지된다.
        await db.commit()
    except Exception:
        await db.rollback()
        raise

    detail = await fetch_optional_metadata(
        client=client, yes24_item_id=book.yes24_item_id,
    )
    return build_library_response(item=item, book=book, detail=detail)
