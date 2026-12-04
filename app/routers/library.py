from fastapi import (
    APIRouter,
    Depends,
    Path,
    Query,
    Response,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.yes24 import (
    Yes24Client,
    get_yes24_client,
)
from app.core.database import get_db
from app.dependencies.auth import get_current_user
from app.models.user import User
from app.models.library_item import ReadingStatus
from app.schemas.library import (
    LibraryCreate,
    LibraryItemResponse,
    LibraryListResponse,
    LibrarySort,
)
from app.schemas.reading_record import (
    ReadingRecordUpdate,
)
from app.schemas.reading_period import ReadingPeriodUpdate
from app.services.reading_period import update_reading_period
from app.schemas.reading_format import ReadingFormatUpdate
from app.services.reading_format import update_reading_format
from app.schemas.reading_review import ReadingReviewUpdate
from app.services.reading_review import update_reading_review
from app.schemas.tag import LibraryTagsUpdate
from app.services.tag import set_library_tags
from app.schemas.reading_progress import (
    ReadingProgressUpdate,
)
from app.services.library import (
    register_library,
    get_library_item,
    get_library_list,
)
from app.services.reading_record import (
    update_reading_record,
    delete_reading_record,
)
from app.services.reading_progress import (
    update_reading_progress,
)


router = APIRouter(
    prefix="/api/v1/library",
    tags=["Library"],
)


@router.post(
    "",
    response_model=LibraryItemResponse,
    status_code=201,
    summary="내 서재 도서 등록",
)
async def create(
    request: LibraryCreate,
    current_user: User = Depends(
        get_current_user
    ),
    db: AsyncSession = Depends(
        get_db
    ),
    client: Yes24Client = Depends(
        get_yes24_client
    ),
):
    return await register_library(
        db=db,
        client=client,
        user_id=current_user.id,
        request=request,
    )


@router.get(
    "",
    response_model=LibraryListResponse,
    summary="내 서재 목록 조회",
)
async def list_items(
    status: ReadingStatus | None = Query(
        default=None
    ),
    page: int = Query(
        default=1,
        ge=1,
    ),
    page_size: int = Query(
        default=20,
        ge=1,
        le=50,
    ),
    sort: LibrarySort = Query(
        default="updated_desc"
    ),
    tag_id: int | None = Query(
        default=None,
        gt=0,
        le=2**53 - 1,
        description="내 태그 ID 필터",
    ),
    finished_year: int | None = Query(None, ge=1900, le=9998),
    finished_month: int | None = Query(None, ge=1, le=12),
    current_user: User = Depends(
        get_current_user
    ),
    db: AsyncSession = Depends(
        get_db
    ),
    client: Yes24Client = Depends(
        get_yes24_client
    ),
):
    return await get_library_list(
        db=db,
        client=client,
        user_id=current_user.id,
        status=status,
        page=page,
        page_size=page_size,
        sort=sort,
        tag_id=tag_id,
        finished_year=finished_year,
        finished_month=finished_month,
    )


@router.get(
    "/{id}",
    response_model=LibraryItemResponse,
    summary="내 서재 도서 상세 조회",
)
async def detail(
    id: int = Path(
        ...,
        gt=0,
        le=2**53 - 1,
        description="내 서재 기록 ID",
    ),
    current_user: User = Depends(
        get_current_user
    ),
    db: AsyncSession = Depends(
        get_db
    ),
    client: Yes24Client = Depends(
        get_yes24_client
    ),
):
    return await get_library_item(
        db=db,
        client=client,
        user_id=current_user.id,
        item_id=id,
    )


@router.patch(
    "/{id}",
    response_model=LibraryItemResponse,
    summary="독서 상태 변경",
)
async def update(
    request: ReadingRecordUpdate,
    id: int = Path(
        ...,
        gt=0,
        le=2**53 - 1,
        description="내 서재 기록 ID",
    ),
    current_user: User = Depends(
        get_current_user
    ),
    db: AsyncSession = Depends(
        get_db
    ),
    client: Yes24Client = Depends(
        get_yes24_client
    ),
):
    return await update_reading_record(
        db=db,
        client=client,
        user_id=current_user.id,
        item_id=id,
        request=request,
    )


@router.patch(
    "/{id}/reading-period",
    response_model=LibraryItemResponse,
    summary="독서 시작일 및 완독일 수정",
)
async def update_period(
    request: ReadingPeriodUpdate,
    id: int = Path(..., gt=0, le=2**53 - 1, description="내 서재 기록 ID"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    client: Yes24Client = Depends(get_yes24_client),
):
    return await update_reading_period(
        db=db, client=client, user_id=current_user.id, item_id=id, request=request,
    )


@router.patch(
    "/{id}/progress",
    response_model=LibraryItemResponse,
    summary="독서 진행률 수정",
)
async def update_progress(
    request: ReadingProgressUpdate,
    id: int = Path(
        ...,
        gt=0,
        le=2**53 - 1,
        description="내 서재 기록 ID",
    ),
    current_user: User = Depends(
        get_current_user
    ),
    db: AsyncSession = Depends(
        get_db
    ),
    client: Yes24Client = Depends(
        get_yes24_client
    ),
):
    return await update_reading_progress(
        db=db,
        client=client,
        user_id=current_user.id,
        item_id=id,
        request=request,
    )


@router.patch(
    "/{id}/format",
    response_model=LibraryItemResponse,
    summary="독서 형태 수정",
)
async def update_format(
    request: ReadingFormatUpdate,
    id: int = Path(..., gt=0, le=2**53 - 1, description="내 서재 기록 ID"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    client: Yes24Client = Depends(get_yes24_client),
):
    return await update_reading_format(
        db=db,
        client=client,
        user_id=current_user.id,
        item_id=id,
        request=request,
    )


@router.put(
    "/{id}/review",
    response_model=LibraryItemResponse,
    summary="별점 및 감상평 수정",
)
async def update_review(
    request: ReadingReviewUpdate,
    id: int = Path(..., gt=0, le=2**53 - 1, description="내 서재 기록 ID"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    client: Yes24Client = Depends(get_yes24_client),
):
    return await update_reading_review(
        db=db,
        client=client,
        user_id=current_user.id,
        item_id=id,
        request=request,
    )


@router.put(
    "/{id}/tags", response_model=LibraryItemResponse, summary="서재 도서 태그 전체 교체",
)
async def set_tags(
    request: LibraryTagsUpdate,
    id: int = Path(..., gt=0, le=2**53 - 1, description="내 서재 기록 ID"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    client: Yes24Client = Depends(get_yes24_client),
):
    return await set_library_tags(db=db, client=client, user_id=current_user.id, item_id=id, request=request)


@router.delete(
    "/{id}",
    status_code=204,
    response_class=Response,
    summary="서재 도서 삭제",
)
async def delete_item(
    id: int = Path(
        ...,
        gt=0,
        le=2**53 - 1,
        description="내 서재 기록 ID",
    ),
    current_user: User = Depends(
        get_current_user
    ),
    db: AsyncSession = Depends(
        get_db
    ),
):
    await delete_reading_record(
        db=db,
        user_id=current_user.id,
        item_id=id,
    )

    return Response(
        status_code=204,
    )