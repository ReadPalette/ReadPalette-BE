from fastapi import (
    APIRouter,
    Depends,
    Path,
    Query,
)

from app.clients.yes24 import (
    Yes24Client,
    get_yes24_client,
)
from app.core.exceptions import AppException
from app.schemas.book import (
    BookDetail,
    BookSearchResponse,
)
from app.schemas.category import (
    CategoryListResponse,
)
from app.services.book import (
    get_book_detail,
    search_books,
)
from app.services.discovery import (
    get_categories,
    get_bestsellers,
)


router = APIRouter(
    prefix="/api/v1/books",
    tags=["Books"],
)


@router.get(
    "/search",
    response_model=BookSearchResponse,
    summary="도서 검색",
)
async def search(
    q: str = Query(
        ...,
        description="도서 검색어 (공백 제거 후 1~100자)",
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
    client: Yes24Client = Depends(
        get_yes24_client
    ),
):
    query = q.strip()

    if not 1 <= len(query) <= 100:
        raise AppException(
            status_code=422,
            code="VALIDATION_ERROR",
            message="입력값을 확인해 주세요.",
            details=[
                {
                    "field": "q",
                    "message": "검색어는 1~100자여야 합니다.",
                }
            ],
        )

    return await search_books(
        client=client,
        query=query,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/categories",
    response_model=CategoryListResponse,
    summary="도서 카테고리 조회",
)
async def categories(
    client: Yes24Client = Depends(
        get_yes24_client
    ),
):
    return await get_categories(
        client=client,
    )


@router.get(
    "/bestsellers",
    response_model=BookSearchResponse,
    summary="카테고리별 베스트셀러 조회",
)
async def bestsellers(
    category_id: str = Query(
        default="001",
        pattern=r"^[0-9]{1,30}$",
        description="YES24 카테고리 ID",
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
    client: Yes24Client = Depends(
        get_yes24_client
    ),
):
    return await get_bestsellers(
        client=client,
        category_id=category_id,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/{item_id}",
    response_model=BookDetail,
    summary="도서 상세 조회",
)
async def detail(
    item_id: int = Path(
        ...,
        gt=0,
        le=2**53 - 1,
        description="YES24 상품 ID",
    ),
    client: Yes24Client = Depends(
        get_yes24_client
    ),
):
    return await get_book_detail(
        client=client,
        item_id=item_id,
    )