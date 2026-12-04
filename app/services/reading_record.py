from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.yes24 import Yes24Client
from app.core.exceptions import AppException
from app.cruds import reading_record as crud
from app.models.base import utc_now
from app.models.library_item import ReadingStatus
from app.schemas.book import BookDetail
from app.schemas.library import LibraryItemResponse
from app.schemas.reading_record import (
    ReadingRecordUpdate,
)
from app.services.book import get_book_detail
from app.services.library import (
    build_library_response,
    fetch_optional_metadata,
    library_not_found,
)


async def fetch_required_metadata(
    client: Yes24Client,
    yes24_item_id: int,
) -> BookDetail:

    try:
        return await get_book_detail(
            client=client,
            item_id=yes24_item_id,
        )

    except AppException as exc:
        if exc.status_code not in (404, 502, 503):
            raise

        raise AppException(
            status_code=503,
            code="UPSTREAM_UNAVAILABLE",
            message=(
                "도서 정보를 확인할 수 없습니다. "
                "잠시 후 다시 시도해 주세요."
            ),
            headers=exc.headers,
        ) from exc


async def update_reading_record(
    db: AsyncSession,
    client: Yes24Client,
    user_id: int,
    item_id: int,
    request: ReadingRecordUpdate,
) -> LibraryItemResponse:

    row = await crud.get_owned_item_for_update(
        db=db,
        user_id=user_id,
        item_id=item_id,
    )

    if row is None:
        raise library_not_found()

    item, book = row

    detail = None

    try:
        if request.status == ReadingStatus.COMPLETED and item.status != ReadingStatus.COMPLETED:
            product_id = book.yes24_item_id
            await db.rollback()
            detail = await fetch_required_metadata(client=client, yes24_item_id=product_id)

            row = await crud.get_owned_item_for_update(db=db, user_id=user_id, item_id=item_id)
            if row is None or row[1].yes24_item_id != product_id:
                raise library_not_found()
            item, book = row

        # 동일한 상태 요청은 기존 기록 유지
        if item.status != request.status:

            now = utc_now()

            # 읽을 예정
            if request.status == (
                ReadingStatus.WANT_TO_READ
            ):
                item.current_page = 0
                item.started_at = None
                item.finished_at = None

            # 읽는 중
            elif request.status == (
                ReadingStatus.READING
            ):
                if item.started_at is None:
                    item.started_at = now

                item.finished_at = None

            # 완독
            elif request.status == (
                ReadingStatus.COMPLETED
            ):
                if detail.total_pages is not None:

                    if detail.total_pages > 2**32 - 1:
                        raise AppException(
                            status_code=503,
                            code="UPSTREAM_UNAVAILABLE",
                            message=(
                                "도서의 전체 페이지 정보를 "
                                "확인할 수 없습니다."
                            ),
                        )

                    item.current_page = detail.total_pages

                if item.started_at is None:
                    item.started_at = now

                item.finished_at = max(
                    now,
                    item.started_at,
                )

            item.status = request.status

            await db.flush()

        await db.commit()

    except Exception:
        await db.rollback()
        raise

    # 완독 처리 과정에서 상세 정보를 조회했다면
    # 해당 데이터를 재사용한다.
    if detail is None:
        detail = await fetch_optional_metadata(
            client=client,
            yes24_item_id=book.yes24_item_id,
        )

    return build_library_response(
        item=item,
        book=book,
        detail=detail,
    )


async def delete_reading_record(
    db: AsyncSession,
    user_id: int,
    item_id: int,
) -> None:

    try:
        deleted = await crud.delete_owned_item(
            db=db,
            user_id=user_id,
            item_id=item_id,
        )

        if not deleted:
            raise library_not_found()

        await db.commit()

    except Exception:
        await db.rollback()
        raise