"""Merge two independently ranked, disjoint YES24 product streams.

BOOK and EBOOK alternate by rank until one stream is exhausted.
No cross-query cache or permanent catalog storage is used.
"""
from typing import Literal

from app.clients.yes24 import Yes24Client
from app.core.exceptions import AppException
from app.schemas.book import BookSearchResponse, BookSummary
from app.services.book import normalize_book, upstream_error


Category = Literal["BOOK", "EBOOK"]
CATEGORIES: tuple[Category, ...] = ("BOOK", "EBOOK")


def changed_results() -> AppException:
    return AppException(
        status_code=503,
        code="UPSTREAM_UNAVAILABLE",
        message="검색 결과가 변경되었습니다. 다시 검색해 주세요.",
    )


async def fetch_category(
    client: Yes24Client, query: str, category: Category,
    page: int, page_size: int, *, allow_duplicate_ids: bool = False,
) -> tuple[list[BookSummary], int]:
    data = await client.get(
        "goods/itemList",
        params={"query": query, "category": category, "page": page,
                "pageSize": page_size, "detail": "N"},
        not_found_codes=("SEARCH_001",),
    )
    if data is None:
        return [], 0

    rows = data.get("items")
    count = data.get("totalCount")
    actual_page = data.get("currentPage")
    actual_size = data.get("pageSize")
    if (not isinstance(rows, list) or type(count) is not int or count < 0
            or type(actual_page) is not int or actual_page != page
            or type(actual_size) is not int or actual_size != page_size):
        raise upstream_error()
    expected = min(page_size, max(0, count - (page - 1) * page_size))
    if len(rows) != expected:
        raise upstream_error()
    books = [normalize_book(row) for row in rows]
    if not allow_duplicate_ids and len({b.yes24_item_id for b in books}) != len(books):
        raise upstream_error()
    return books, count


def stream_position(index: int, book_count: int, ebook_count: int) -> tuple[Category, int]:
    paired = min(book_count, ebook_count)
    if index < 2 * paired:
        return CATEGORIES[index % 2], index // 2
    category: Category = "BOOK" if book_count > ebook_count else "EBOOK"
    return category, index - paired


async def search_books(
    client: Yes24Client, query: str, page: int, page_size: int,
) -> BookSearchResponse:
    # Request-local cache only. The first page of each stream gives its count.
    loaded: dict[tuple[Category, int], list[BookSummary]] = {}
    counts: dict[Category, int] = {}
    for category in CATEGORIES:
        rows, count = await fetch_category(client, query, category, 1, page_size)
        loaded[category, 1] = rows
        counts[category] = count

    total = sum(counts.values())
    start = (page - 1) * page_size
    result: list[BookSummary] = []
    for index in range(start, min(start + page_size, total)):
        category, rank = stream_position(index, counts["BOOK"], counts["EBOOK"])
        upstream_page, offset = divmod(rank, page_size)
        key = (category, upstream_page + 1)
        if key not in loaded:
            rows, count = await fetch_category(client, query, category, key[1], page_size)
            if count != counts[category]:
                raise changed_results()
            loaded[key] = rows
        result.append(loaded[key][offset])

    # Do not silently drop duplicates: that would make total_count inaccurate.
    # BOOK/EBOOK disjointness is a provider assumption to verify with real data.
    seen: set[int] = set()
    for rows in loaded.values():
        for book in rows:
            if book.yes24_item_id in seen:
                raise upstream_error()
            seen.add(book.yes24_item_id)

    return BookSearchResponse(
        items=result, page=page, page_size=page_size,
        total_count=total, total_pages=(total + page_size - 1) // page_size,
    )
