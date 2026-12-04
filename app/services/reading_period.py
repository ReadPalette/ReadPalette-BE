from datetime import date, datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.yes24 import Yes24Client
from app.core.exceptions import AppException
from app.core.reading_dates import KST, utc_midnight
from app.cruds.reading_record import get_owned_item_for_update
from app.models.base import utc_now
from app.models.library_item import LibraryItem, ReadingStatus
from app.schemas.library import LibraryItemResponse
from app.schemas.reading_period import ReadingPeriodUpdate
from app.services.library import build_library_response, fetch_optional_metadata, library_not_found


def _kst_date(value: datetime) -> date:
    return value.replace(tzinfo=timezone.utc).astimezone(KST).date()


def _updated_timestamp(requested: date | None, stored: datetime | None, today: date) -> datetime | None:
    if requested is None:
        return stored
    if requested > today:
        raise AppException(422, "VALIDATION_ERROR", "미래 날짜는 지정할 수 없습니다.")
    if stored is not None and requested == _kst_date(stored):
        return stored
    if requested < date(1000, 1, 2):
        raise AppException(422, "VALIDATION_ERROR", "저장 가능한 날짜 범위를 벗어났습니다.")
    return utc_midnight(requested)


def _updated_period(
    item: LibraryItem, request: ReadingPeriodUpdate, now: datetime,
) -> tuple[datetime | None, datetime | None]:
    if item.status == ReadingStatus.WANT_TO_READ:
        raise AppException(400, "BAD_REQUEST", "읽을 예정인 도서는 독서 기간을 수정할 수 없습니다.")
    if item.status == ReadingStatus.READING and request.finished_date is not None:
        raise AppException(400, "BAD_REQUEST", "완독한 도서만 완독일을 수정할 수 있습니다.")

    today = _kst_date(now)
    started = _updated_timestamp(request.started_date, item.started_at, today)
    finished = _updated_timestamp(request.finished_date, item.finished_at, today)
    if started is not None and finished is not None and finished < started:
        if request.finished_date != _kst_date(started) or finished == item.finished_at:
            raise AppException(422, "VALIDATION_ERROR", "완독일은 시작일보다 이전일 수 없습니다.")
        # A changed finish date uses the retained start as its lower bound on the same KST day.
        finished = started

    if any(value is not None and value > now for value in (started, finished)):
        raise AppException(422, "VALIDATION_ERROR", "독서 시각은 현재 시각보다 이후일 수 없습니다.")
    return started, finished


async def update_reading_period(
    db: AsyncSession, client: Yes24Client, user_id: int, item_id: int, request: ReadingPeriodUpdate,
) -> LibraryItemResponse:
    try:
        row = await get_owned_item_for_update(db=db, user_id=user_id, item_id=item_id)
        if row is None:
            raise library_not_found()
        item, book = row
        started, finished = _updated_period(item, request, utc_now())
        if (started, finished) != (item.started_at, item.finished_at):
            item.started_at, item.finished_at = started, finished
            await db.flush()
        await db.commit()
    except Exception:
        await db.rollback()
        raise

    detail = await fetch_optional_metadata(client=client, yes24_item_id=book.yes24_item_id)
    return build_library_response(item=item, book=book, detail=detail)
