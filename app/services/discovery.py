import re

from app.clients.yes24 import Yes24Client
from app.core.exceptions import AppException
from app.schemas.book import BookSearchResponse
from app.schemas.category import (
    CategoryResponse,
    CategoryListResponse,
)
from app.services.book import (
    normalize_book,
    normalize_text,
    normalize_yes24_url,
    upstream_error,
)


async def fetch_category_rows(client: Yes24Client) -> list[dict]:

    data = await client.get(
        "category/list",
    )

    if data is None:
        raise upstream_error()

    raw_categories = data.get("data")

    if not isinstance(raw_categories, list) or any(not isinstance(row, dict) for row in raw_categories):
        raise upstream_error()
    return raw_categories


async def get_categories(client: Yes24Client) -> CategoryListResponse:
    raw_categories = await fetch_category_rows(client)
    categories = []

    seen_ids = set()

    for item in raw_categories:

        category_id = normalize_text(
            item.get("categoryId")
        )

        category_name = normalize_text(
            item.get("categoryName")
        )

        category_full_path = normalize_text(
            item.get("categoryFullPath")
        )

        if category_full_path is None:
            raise upstream_error()

        # 국내도서 카테고리만 반환
        root = category_full_path.split(">")[0].strip()

        if root != "국내도서":
            continue

        if (
            category_id is None
            or re.fullmatch(
                r"[0-9]{1,30}",
                category_id,
            ) is None
            or category_name is None
        ):
            raise upstream_error()

        if category_id in seen_ids:
            continue

        category_url = normalize_yes24_url(
            item.get("categoryUrl")
        )

        if category_url is None:
            raise upstream_error()

        categories.append(
            CategoryResponse(
                category_id=category_id,
                category_name=category_name,
                category_full_path=category_full_path,
                category_url=category_url,
            )
        )

        seen_ids.add(category_id)

    return CategoryListResponse(
        items=categories,
    )


async def get_bestsellers(
    client: Yes24Client,
    category_id: str,
    page: int,
    page_size: int,
) -> BookSearchResponse:

    categories = await get_categories(
        client
    )

    valid_category_ids = {
        category.category_id
        for category in categories.items
    }

    if category_id not in valid_category_ids:
        raise AppException(
            status_code=404,
            code="NOT_FOUND",
            message="존재하지 않는 도서 카테고리입니다.",
        )

    return await fetch_bestseller_page(client, category_id, page, page_size)


async def fetch_bestseller_page(
    client: Yes24Client, category_id: str, page: int, page_size: int,
) -> BookSearchResponse:
    data = await client.get(
        "category/bestseller",
        params={
            "categoryId": category_id,
            "sex": "A",
            "age": 255,
            "page": page,
            "pageSize": page_size,
            "detail": "N",
        },
        not_found_codes=("BEST_001",),
    )

    if data is None:
        return BookSearchResponse(
            items=[],
            page=page,
            page_size=page_size,
            total_count=0,
            total_pages=0,
        )

    raw_items = data.get("items")
    total_count = data.get("totalCount")
    current_page = data.get("currentPage")
    actual_page_size = data.get("pageSize")

    if (
        not isinstance(raw_items, list)
        or type(total_count) is not int
        or total_count < 0
        or type(current_page) is not int
        or current_page < 1
        or type(actual_page_size) is not int
        or not 1 <= actual_page_size <= 50
        or len(raw_items) > actual_page_size
        or len(raw_items) > total_count
    ):
        raise upstream_error()

    items = [
        normalize_book(item)
        for item in raw_items
    ]

    total_pages = (
        total_count + actual_page_size - 1
    ) // actual_page_size

    return BookSearchResponse(
        items=items,
        page=current_page,
        page_size=actual_page_size,
        total_count=total_count,
        total_pages=total_pages,
    )