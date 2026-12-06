import asyncio

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.yes24 import Yes24Client
from app.core.exceptions import AppException
from app.core.reading_dates import period_bounds
from app.cruds import library as crud
from app.cruds import tag as tag_crud
from app.models.base import utc_now
from app.models.book import Book
from app.models.library_item import (
    LibraryItem,
    ReadingStatus,
)
from app.schemas.book import (
    BookDetail,
    BookSummary,
)
from app.schemas.library import (
    LibraryCreate,
    LibraryItemResponse,
    LibraryListResponse,
    LibrarySort,
    TagSummary,
)
from app.services.book import (
    get_book_detail,
    upstream_error,
)
from app.services.book_metadata import BookMetadata, get_display_metadata


def library_not_found() -> AppException:
    return AppException(
        status_code=404,
        code="NOT_FOUND",
        message="서재에 등록된 도서를 찾을 수 없습니다.",
    )


def duplicate_library_item() -> AppException:
    return AppException(
        status_code=409,
        code="LIBRARY_ITEM_EXISTS",
        message="이미 서재에 등록된 도서입니다.",
    )


def calculate_progress(
    status: ReadingStatus,
    current_page: int,
    total_pages: int | None,
) -> float | None:

    if status == ReadingStatus.COMPLETED:
        return 100.0

    if total_pages is None or total_pages <= 0:
        return None

    return round(
        min(
            100.0,
            current_page / total_pages * 100,
        ),
        1,
    )


def build_library_response(
    item: LibraryItem,
    book: Book,
    detail: BookDetail | BookMetadata | None,
    tags: list[TagSummary] | None = None,
) -> LibraryItemResponse:

    total_pages = (
        detail.total_pages
        if detail is not None
        else None
    )

    summary = (
        BookSummary.model_validate(
            detail.model_dump()
        )
        if detail is not None
        else None
    )

    return LibraryItemResponse(
        id=item.id,
        yes24_item_id=book.yes24_item_id,
        status=item.status,
        reading_format=item.reading_format,
        current_page=item.current_page,
        total_pages=total_pages,

        progress_percent=calculate_progress(
            status=item.status,
            current_page=item.current_page,
            total_pages=total_pages,
        ),

        rating=(
            float(item.rating)
            if item.rating is not None
            else None
        ),

        review=item.review,
        started_at=item.started_at,
        finished_at=item.finished_at,
        created_at=item.created_at,
        updated_at=item.updated_at,

        tags=tags if tags is not None else [TagSummary.model_validate(t, from_attributes=True) for t in item.tags],

        metadata_status=(
            "AVAILABLE"
            if detail is not None
            else "UNAVAILABLE"
        ),

        book=summary,
    )


async def fetch_optional_metadata(
    client: Yes24Client,
    yes24_item_id: int,
) -> BookDetail | BookMetadata | None:

    try:
        return await get_display_metadata(
            client,
            yes24_item_id,
            lambda: get_book_detail(client=client, item_id=yes24_item_id),
        )

    except AppException as exc:
        if exc.status_code in (404, 502, 503):
            return None

        raise


async def register_library(
    db: AsyncSession,
    client: Yes24Client,
    user_id: int,
    request: LibraryCreate,
) -> LibraryItemResponse:

    duplicate = await crud.find_duplicate(
        db=db,
        user_id=user_id,
        yes24_item_id=request.yes24_item_id,
    )

    if duplicate is not None:
        raise duplicate_library_item()

    await db.rollback()
    # 실제로 존재하는 상품인지 외부 API로 확인
    detail = await get_book_detail(
        client=client,
        item_id=request.yes24_item_id,
    )

    now = utc_now()

    current_page = 0
    started_at = None
    finished_at = None

    if request.status == ReadingStatus.READING:
        started_at = now

    elif request.status == ReadingStatus.COMPLETED:
        started_at = now
        finished_at = now

        current_page = detail.total_pages or 0

        if current_page > 2**32 - 1:
            raise upstream_error()

    try:
        book = await crud.upsert_book(
            db=db,
            yes24_item_id=detail.yes24_item_id,
            isbn13=detail.isbn13,
        )

        item = await crud.create_library_item(
            db=db,
            user_id=user_id,
            book_id=book.id,
            status=request.status,
            reading_format=request.reading_format,
            current_page=current_page,
            started_at=started_at,
            finished_at=finished_at,
        )

        response = build_library_response(
            item=item,
            book=book,
            detail=detail,
        )

        await db.commit()

    except IntegrityError as exc:
        await db.rollback()

        error_args = getattr(
            exc.orig,
            "args",
            (),
        )

        if (
            error_args
            and error_args[0] == 1062
            and "uq_library_items_user_book"
            in str(exc.orig)
        ):
            raise duplicate_library_item() from exc

        raise

    return response


async def get_library_item(
    db: AsyncSession,
    client: Yes24Client,
    user_id: int,
    item_id: int,
) -> LibraryItemResponse:

    row = await crud.get_owned_item(
        db=db,
        user_id=user_id,
        item_id=item_id,
    )

    if row is None:
        raise library_not_found()

    item, book = row
    await db.commit()  # Preserve loaded scalars/tags while releasing the read transaction.

    detail = await fetch_optional_metadata(
        client=client,
        yes24_item_id=book.yes24_item_id,
    )

    return build_library_response(
        item=item,
        book=book,
        detail=detail,
    )


async def get_library_list(
    db: AsyncSession,
    client: Yes24Client,
    user_id: int,
    status: ReadingStatus | None,
    page: int,
    page_size: int,
    sort: LibrarySort,
    tag_id: int | None = None,
    finished_year: int | None = None,
    finished_month: int | None = None,
) -> LibraryListResponse:

    period_kwargs = {}
    if finished_month is not None and finished_year is None:
        raise AppException(status_code=422, code="VALIDATION_ERROR", message="완독 월 필터에는 연도가 필요합니다.")
    if finished_year is not None:
        if status not in (None, ReadingStatus.COMPLETED):
            raise AppException(status_code=422, code="VALIDATION_ERROR", message="완독 기간은 COMPLETED 상태에서만 조회할 수 있습니다.")
        status = ReadingStatus.COMPLETED
        period_kwargs["finished_range"] = period_bounds(finished_year, finished_month)

    if tag_id is not None and await tag_crud.get_owned_tag(db=db, user_id=user_id, tag_id=tag_id) is None:
        raise AppException(status_code=404, code="NOT_FOUND", message="태그를 찾을 수 없습니다.")

    rows, total_count = (
        await crud.list_owned_items(
            db=db,
            user_id=user_id,
            status=status,
            page=page,
            page_size=page_size,
            sort=sort,
            tag_id=tag_id,
            **period_kwargs,
        )
    )

    await db.commit()

    # 한 요청에서 동시에 실행되는
    # YES24 호출은 최대 4개로 제한
    semaphore = asyncio.Semaphore(4)

    async def enrich(row):
        item, book = row

        async with semaphore:
            detail = await fetch_optional_metadata(
                client=client,
                yes24_item_id=book.yes24_item_id,
            )

        return build_library_response(
            item=item,
            book=book,
            detail=detail,
        )

    items = await asyncio.gather(
        *(enrich(row) for row in rows)
    )

    total_pages = (
        total_count + page_size - 1
    ) // page_size

    return LibraryListResponse(
        items=list(items),
        page=page,
        page_size=page_size,
        total_count=total_count,
        total_pages=total_pages,
    )