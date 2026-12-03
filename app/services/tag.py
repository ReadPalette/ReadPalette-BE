from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.yes24 import Yes24Client
from app.core.exceptions import AppException
from app.cruds import tag as crud
from app.cruds import reading_record as record_crud
from app.models.base import utc_now
from app.schemas.library import LibraryItemResponse, TagSummary
from app.schemas.tag import LibraryTagsUpdate, TagCreate, TagListResponse
from app.services.library import build_library_response, fetch_optional_metadata, library_not_found


def tag_not_found() -> AppException:
    return AppException(status_code=404, code="NOT_FOUND", message="태그를 찾을 수 없습니다.")


def translate_db_error(exc: Exception) -> AppException | None:
    args = getattr(getattr(exc, "orig", None), "args", ())
    if isinstance(exc, IntegrityError) and args and args[0] == 1062 and "uq_tags_user_name" in str(exc.orig):
        return AppException(status_code=409, code="TAG_ALREADY_EXISTS", message="이미 존재하는 태그입니다.")
    if isinstance(exc, OperationalError) and args and args[0] in (1205, 1213):
        return AppException(status_code=503, code="SERVICE_UNAVAILABLE", message="잠시 후 다시 시도해 주세요.", headers={"Retry-After": "1"})
    return None


async def get_tags(db: AsyncSession, user_id: int) -> TagListResponse:
    tags = await crud.list_tags(db=db, user_id=user_id)
    return TagListResponse(items=[TagSummary.model_validate(t, from_attributes=True) for t in tags])


async def create_tag(db: AsyncSession, user_id: int, request: TagCreate) -> TagSummary:
    try:
        tag = await crud.create_tag(db=db, user_id=user_id, name=request.name)
        response = TagSummary.model_validate(tag, from_attributes=True)
        await db.commit()
        return response
    except Exception as exc:
        await db.rollback()
        mapped = translate_db_error(exc)
        if mapped is not None:
            raise mapped from exc
        raise


async def delete_tag(db: AsyncSession, user_id: int, tag_id: int) -> None:
    try:
        if not await crud.delete_tag(db=db, user_id=user_id, tag_id=tag_id):
            raise tag_not_found()
        await db.commit()
    except Exception as exc:
        await db.rollback()
        mapped = translate_db_error(exc)
        if mapped is not None:
            raise mapped from exc
        raise


async def set_library_tags(
    db: AsyncSession, client: Yes24Client, user_id: int, item_id: int, request: LibraryTagsUpdate,
) -> LibraryItemResponse:
    try:
        row = await record_crud.get_owned_item_for_update(db=db, user_id=user_id, item_id=item_id)
        if row is None:
            raise library_not_found()
        item, book = row
        tags = await crud.lock_owned_tags(db=db, user_id=user_id, tag_ids=request.tag_ids)
        if {tag.id for tag in tags} != set(request.tag_ids):
            raise tag_not_found()
        # Verify the entire list before removing a single old association.
        await crud.replace_item_tags(db=db, user_id=user_id, item_id=item_id, tag_ids=request.tag_ids)
        item.updated_at = utc_now()
        await db.flush()
        # The view-only relationship still contains the old snapshot. Use the validated tags for this response.
        summaries = [TagSummary.model_validate(tag, from_attributes=True) for tag in tags]
        await db.commit()
    except Exception as exc:
        await db.rollback()
        mapped = translate_db_error(exc)
        if mapped is not None:
            raise mapped from exc
        raise

    detail = await fetch_optional_metadata(client=client, yes24_item_id=book.yes24_item_id)
    return build_library_response(item=item, book=book, detail=detail, tags=summaries)
