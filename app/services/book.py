from datetime import datetime, date
from urllib.parse import urlsplit

from app.clients.yes24 import Yes24Client
from app.core.exceptions import AppException
from app.schemas.book import (
    BookSummary,
    BookSearchResponse,
)


def upstream_error() -> AppException:
    return AppException(
        status_code=502,
        code="UPSTREAM_ERROR",
        message="YES24 도서 데이터 형식이 올바르지 않습니다.",
    )


def normalize_text(value) -> str | None:
    if not isinstance(value, str):
        return None

    return value.strip() or None


def normalize_date(value) -> date | None:
    value = normalize_text(value)

    if value is None:
        return None

    for date_format in (
        "%Y%m%d",
        "%Y-%m-%d",
    ):
        try:
            return datetime.strptime(
                value,
                date_format,
            ).date()

        except ValueError:
            continue

    return None


def normalize_isbn13(value) -> str | None:
    value = normalize_text(value)

    if (
        value
        and len(value) == 13
        and value.isascii()
        and value.isdecimal()
    ):
        return value

    return None


def normalize_yes24_url(value) -> str | None:
    value = normalize_text(value)

    if value is None:
        return None

    try:
        parsed = urlsplit(value)
        host = parsed.hostname or ""

        if (
            parsed.scheme == "https"
            and not parsed.username
            and not parsed.password
            and (
                host == "yes24.com"
                or host.endswith(".yes24.com")
            )
        ):
            return value

    except ValueError:
        pass

    return None


def normalize_book(item: dict) -> BookSummary:
    if not isinstance(item, dict):
        raise upstream_error()

    item_id = item.get("itemId")
    title = normalize_text(item.get("title"))

    if (
        type(item_id) is not int
        or not 1 <= item_id <= 2**53 - 1
        or title is None
    ):
        raise upstream_error()

    product_url = normalize_yes24_url(
        item.get("link")
    )

    if product_url is None:
        product_url = (
            "https://www.yes24.com/product/goods/"
            f"{item_id}"
        )

    return BookSummary(
        yes24_item_id=item_id,
        isbn13=normalize_isbn13(
            item.get("isbn13")
        ),
        title=title,
        author=normalize_text(
            item.get("author")
        ),
        publisher=normalize_text(
            item.get("publisher")
        ),
        published_date=normalize_date(
            item.get("publishDate")
        ),
        category_name=normalize_text(
            item.get("goodsSortNm")
        ),
        cover_url=normalize_yes24_url(
            item.get("cover")
        ),
        product_url=product_url,
    )


async def search_books(
    client: Yes24Client,
    query: str,
    page: int,
    page_size: int,
) -> BookSearchResponse:

    data = await client.get(
        "goods/itemList",
        params={
            "query": query,
            "category": "BOOK",
            "page": page,
            "pageSize": page_size,
            "detail": "N",
        },
        not_found_codes=("SEARCH_001",),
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