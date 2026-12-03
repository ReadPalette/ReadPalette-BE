from datetime import timedelta, timezone

from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.yes24 import Yes24Client
from app.core.exceptions import AppException
from app.cruds import library as library_crud
from app.cruds import reading_session as crud
from app.models.base import utc_now
from app.models.library_item import ReadingStatus
from app.models.reading_session import ReadingSession
from app.schemas.reading_session import (
    ReadingSessionCreate,
    ReadingSessionResponse,
)
from app.services.library import library_not_found
from app.services.reading_record import fetch_required_metadata


MAX_PAGE = 2**32 - 1
# 신규 기록은 현재 대한민국 표준시(UTC+09:00)를 사용한다.
KST = timezone(timedelta(hours=9))


def ensure_reading(status: ReadingStatus) -> None:
    if status != ReadingStatus.READING:
        raise AppException(
            status_code=400,
            code="BAD_REQUEST",
            message="읽는 중인 도서만 독서 활동을 기록할 수 있습니다.",
        )


def replay_response(
    record: ReadingSession, item_id: int, pages_read: int,
) -> ReadingSessionResponse:
    if record.library_item_id != item_id or record.pages_read != pages_read:
        raise AppException(
            status_code=409,
            code="CONFLICT",
            message="동일한 request_id가 다른 독서 기록 요청에 사용되었습니다.",
        )
    return ReadingSessionResponse.model_validate(record)


def mysql_error_number(exc: Exception) -> int | None:
    args = getattr(getattr(exc, "orig", None), "args", ())
    return args[0] if args and isinstance(args[0], int) else None


def is_request_duplicate(exc: IntegrityError) -> bool:
    return (
        mysql_error_number(exc) == 1062
        and "uq_reading_sessions_user_request" in str(exc.orig)
    )


def retryable_conflict() -> AppException:
    return AppException(
        status_code=503,
        code="SERVICE_UNAVAILABLE",
        message="독서 기록 처리 중 충돌이 발생했습니다. 동일한 request_id로 다시 시도해 주세요.",
        headers={"Retry-After": "1"},
    )


async def create_reading_session(
    db: AsyncSession,
    client: Yes24Client,
    user_id: int,
    item_id: int,
    request: ReadingSessionCreate,
) -> tuple[ReadingSessionResponse, bool]:
    """Return (session, created). A retry returns the original snapshot."""
    request_id = str(request.request_id)

    try:
        # 먼저 소유권 확인: 타인 기록에는 UUID 충돌 정보도 공개하지 않는다.
        row = await library_crud.get_owned_item(
            db=db, user_id=user_id, item_id=item_id,
        )
        if row is None:
            raise library_not_found()

        item, book = row
        existing = await crud.find_session(db, user_id, request_id)
        if existing is not None:
            # 이미 성공한 요청은 상태가 변했거나 외부 API가 실패해도 재사용한다.
            response = replay_response(existing, item_id, request.pages_read)
            await db.commit()
            return response, False

        ensure_reading(item.status)
        # rollback 후 ORM 객체가 만료되므로 원시 값만 미리 보관한다.
        book_id = item.book_id
        product_id = book.yes24_item_id

        # 인증/소유권 확인에 사용한 읽기 트랜잭션을 닫는다.
        # 네트워크 I/O 중에는 DB row lock 및 기존 snapshot을 유지하지 않는다.
        await db.rollback()
        detail = await fetch_required_metadata(
            client=client, yes24_item_id=product_id,
        )

        # 새 트랜잭션에서 소유권, 상태 및 현재 페이지를 최신 값으로 검증한다.
        item = await crud.lock_owned_item(db, user_id, item_id)
        if item is None:
            raise library_not_found()
        if item.book_id != book_id:
            raise AppException(
                status_code=409,
                code="CONFLICT",
                message="서재 도서가 변경되었습니다. 다시 조회해 주세요.",
            )

        # 첫 consistent read를 잠금 획득 후 수행한다.
        # 동일 서재의 앞선 transaction이 저장한 UUID도 이 시점에 확인한다.
        existing = await crud.find_session(db, user_id, request_id)
        if existing is not None:
            response = replay_response(existing, item_id, request.pages_read)
            await db.commit()
            return response, False

        ensure_reading(item.status)
        new_page = item.current_page + request.pages_read
        if new_page > MAX_PAGE or (
            detail.total_pages is not None and new_page > detail.total_pages
        ):
            raise AppException(
                status_code=422,
                code="VALIDATION_ERROR",
                message="기록할 페이지 수가 허용되는 전체 페이지 범위를 초과합니다.",
            )

        now = utc_now()
        reading_date = now.replace(tzinfo=timezone.utc).astimezone(KST).date()
        item.current_page = new_page
        # 전체 페이지에 도달해도 명시적인 완독 요청 전에는 READING 유지.
        record = await crud.create_session(
            db,
            user_id=user_id,
            item_id=item_id,
            request_id=request_id,
            reading_date=reading_date,
            pages_read=request.pages_read,
            current_page_after=new_page,
            created_at=now,
        )
        response = ReadingSessionResponse.model_validate(record)
        await db.commit()
        return response, True

    except IntegrityError as exc:
        # 다른 서재에서 동일 사용자/UUID가 동시에 삽입되면 UNIQUE 제약이 최종 보장.
        # 실패한 transaction의 current_page 변경도 함께 롤백된다.
        await db.rollback()
        if not is_request_duplicate(exc):
            raise
        try:
            existing = await crud.find_session(db, user_id, request_id)
            if existing is None:
                # 충돌 직후 원래 서재가 삭제된 경우 등. 동일 UUID로 재시도.
                raise retryable_conflict() from exc
            response = replay_response(existing, item_id, request.pages_read)
            await db.commit()
            return response, False
        except Exception:
            await db.rollback()
            raise

    except OperationalError as exc:
        await db.rollback()
        if mysql_error_number(exc) in (1205, 1213):
            raise retryable_conflict() from exc
        raise

    except Exception:
        await db.rollback()
        raise
