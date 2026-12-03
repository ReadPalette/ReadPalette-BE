from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.yes24 import Yes24Client
from app.core.exceptions import AppException
from app.cruds import reading_record as crud
from app.models.library_item import ReadingStatus
from app.schemas.library import LibraryItemResponse
from app.schemas.reading_progress import ReadingProgressUpdate
from app.services.library import (
    build_library_response,
    library_not_found,
)
from app.services.reading_record import (
    fetch_required_metadata,
)


async def update_reading_progress(
    db: AsyncSession,
    client: Yes24Client,
    user_id: int,
    item_id: int,
    request: ReadingProgressUpdate,
) -> LibraryItemResponse:

    try:
        row = await crud.get_owned_item_for_update(
            db=db,
            user_id=user_id,
            item_id=item_id,
        )

        if row is None:
            raise library_not_found()

        item, book = row

        # 읽는 중인 도서만 진행률 수정 가능
        if item.status != ReadingStatus.READING:
            raise AppException(
                status_code=400,
                code="BAD_REQUEST",
                message=(
                    "읽는 중인 도서만 "
                    "독서 진행률을 수정할 수 있습니다."
                ),
            )

        # 전체 페이지 확인
        detail = await fetch_required_metadata(
            client=client,
            yes24_item_id=book.yes24_item_id,
        )

        total_pages = detail.total_pages

        # 전체 페이지 수가 알려진 경우 상한 검증
        if (
            total_pages is not None
            and request.current_page > total_pages
        ):
            raise AppException(
                status_code=422,
                code="VALIDATION_ERROR",
                message=(
                    f"현재 페이지는 전체 페이지 "
                    f"수({total_pages})를 초과할 수 없습니다."
                ),
            )

        # 동일 페이지 요청이면 변경하지 않음
        if item.current_page != request.current_page:
            item.current_page = request.current_page

            await db.flush()

        # 진행률 100%가 되어도
        # READING 상태를 그대로 유지한다.

        response = build_library_response(
            item=item,
            book=book,
            detail=detail,
        )

        await db.commit()

    except Exception:
        await db.rollback()
        raise

    return response