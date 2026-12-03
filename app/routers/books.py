from fastapi import (
    APIRouter,
    Depends,
    Query,
)

from app.clients.yes24 import (
    Yes24Client,
    get_yes24_client,
)
from app.core.exceptions import AppException
from app.schemas.book import BookSearchResponse
from app.services.book import search_books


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