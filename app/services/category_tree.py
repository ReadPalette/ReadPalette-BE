import asyncio
import hashlib
import json
import re
from dataclasses import dataclass, field
from itertools import zip_longest

from app.clients.yes24 import Yes24Client
from app.core.exceptions import AppException
from app.schemas.book import BookSearchResponse, BookSummary
from app.schemas.category_tree import CategorySource, CategoryTreeNode, CategoryTreeResponse, GenreBestsellerResponse
from app.services import category_cursor as cursors
from app.services.book import normalize_text, normalize_yes24_url, upstream_error
from app.services.discovery import fetch_bestseller_page, fetch_category_rows

DOMESTIC_ROOT = "국내도서"
EBOOK_ROOTS = frozenset({"ebook", "전자책"})
SUPPORTED_ROOTS = {DOMESTIC_ROOT} | EBOOK_ROOTS
MAX_CONCURRENCY = 2

CategoryPath = tuple[str, ...]


@dataclass(frozen=True)
class CategoryPolicy:
    # Digital paths must have path-specific evidence before they are enabled.
    verified_digital_paths: frozenset[CategoryPath] = frozenset()
    # Exact, reviewed path aliases. Descendants require their own equivalence evidence.
    equivalent_paths: dict[CategoryPath, CategoryPath] = field(default_factory=dict)


CATEGORY_POLICY = CategoryPolicy()


def _digest(values: object) -> str:
    return hashlib.sha256(json.dumps(values, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def _category_sources(rows: list[dict]) -> dict[str, tuple[CategoryPath, CategorySource]]:
    sources = {}
    for row in rows:
        raw_path = normalize_text(row.get("categoryFullPath"))
        if raw_path is None:
            raise upstream_error()
        parts = tuple(part.strip() for part in raw_path.split(">"))
        root = parts[0].casefold()
        if root not in SUPPORTED_ROOTS:
            continue
        path = (root, *parts[1:])
        category_id = normalize_text(row.get("categoryId"))
        name = normalize_text(row.get("categoryName"))
        url = normalize_yes24_url(row.get("categoryUrl"))
        if not all(path) or not category_id or not re.fullmatch(r"[0-9]{1,30}", category_id) or not name or not url:
            raise upstream_error()
        source = CategorySource(
            category_id=category_id, category_name=name, category_full_path=raw_path, category_url=url,
        )
        previous = sources.get(category_id)
        if previous is not None:
            previous_path, previous_source = previous
            if (path, name, url) != (previous_path, previous_source.category_name, previous_source.category_url):
                raise upstream_error()
            continue
        sources[category_id] = (path, source)
    return sources


async def _load_tree(
    client: Yes24Client,
) -> tuple[CategoryTreeResponse, dict[str, CategoryTreeNode], dict[str, list[str]]]:
    policy = CATEGORY_POLICY
    sources = _category_sources(await fetch_category_rows(client))
    roots: list[CategoryTreeNode] = []
    nodes: dict[CategoryPath, CategoryTreeNode] = {}
    by_id: dict[str, CategoryTreeNode] = {}
    selectable_sources: dict[str, list[str]] = {}

    # Domestic sources precede digital sources, with string ID order within each root.
    ordered_sources = sorted(
        sources.values(), key=lambda row: (row[0][0] != DOMESTIC_ROOT, row[0][0], row[1].category_id),
    )
    for path, source in ordered_sources:
        display_path = policy.equivalent_paths.get(path, path)
        children = roots
        for depth in range(2, len(display_path) + 1):
            prefix = display_path[:depth]
            node = nodes.get(prefix)
            if node is None:
                node = CategoryTreeNode(id=_digest(prefix), name=prefix[-1])
                nodes[prefix] = node
                by_id[node.id] = node
                children.append(node)
            children = node.children
        if len(display_path) > 1:
            node.sources.append(source)
            if path[0] == DOMESTIC_ROOT or path in policy.verified_digital_paths:
                selectable_sources.setdefault(node.id, []).append(source.category_id)

    roots.sort(key=lambda node: (node.name, node.id))
    for node in nodes.values():
        node.children.sort(key=lambda child: (child.name, child.id))
        node.selectable = 1 <= len(selectable_sources.get(node.id, ())) <= cursors.MAX_SOURCES
    return CategoryTreeResponse(items=roots), by_id, selectable_sources


async def get_category_tree(client: Yes24Client) -> CategoryTreeResponse:
    tree, _, _ = await _load_tree(client)
    return tree


async def _source_page(
    client: Yes24Client, source_id: str, semaphore: asyncio.Semaphore,
) -> BookSearchResponse | None:
    async with semaphore:
        try:
            result = await fetch_bestseller_page(client, source_id, page=1, page_size=cursors.SOURCE_PAGE_SIZE)
            if (
                result.page != 1 or result.page_size != cursors.SOURCE_PAGE_SIZE
                or len(result.items) != min(result.total_count, result.page_size)
            ):
                raise upstream_error()
            return result
        except AppException as exc:
            if exc.status_code not in (404, 429, 502, 503):
                raise
            return None


async def get_genre_bestsellers(
    client: Yes24Client, node_id: str, limit: int, cursor: str | None,
) -> GenreBestsellerResponse:
    position = cursors.decode_cursor(cursor, node_id, limit) if cursor is not None else None
    _, nodes, selectable_sources = await _load_tree(client)
    node = nodes.get(node_id)
    if node is None:
        raise AppException(404, "NOT_FOUND", "존재하지 않는 도서 분류입니다.")
    if not node.selectable:
        raise AppException(400, "BAD_REQUEST", "하위 분류를 선택해 주세요.")

    ids = selectable_sources[node_id]
    semaphore = asyncio.Semaphore(MAX_CONCURRENCY)
    results = await asyncio.gather(
        *(_source_page(client, source_id, semaphore) for source_id in ids),
        return_exceptions=True,
    )
    pages: dict[str, BookSearchResponse] = {}
    for source_id, result in zip(ids, results):
        if isinstance(result, BaseException):
            raise result
        if result is not None:
            pages[source_id] = result
    if not pages:
        raise AppException(503, "UPSTREAM_UNAVAILABLE", "분류별 도서 목록을 조회할 수 없습니다.")

    books: dict[int, BookSummary] = {}
    for rank in zip_longest(*(page.items for page in pages.values())):
        for book in rank:
            if book is not None:
                books.setdefault(book.yes24_item_id, book)

    successful = tuple(pages)
    fingerprint = _digest([ids, list(books)])
    offset = 0
    if position is not None:
        if position.successful_sources != successful or position.fingerprint != fingerprint:
            raise AppException(409, "CATEGORY_RESULTS_CHANGED", "탐색 결과가 바뀌었습니다. 처음부터 다시 조회해 주세요.")
        offset = position.offset
        if offset >= len(books):
            raise cursors.invalid_cursor()

    next_offset = offset + limit
    next_cursor = None
    if next_offset < len(books):
        next_cursor = cursors.encode_cursor(node_id, limit, cursors.CategoryCursor(next_offset, successful, fingerprint))
    return GenreBestsellerResponse(
        items=list(books.values())[offset:next_offset],
        next_cursor=next_cursor,
        partial=len(pages) != len(ids),
        truncated=any(page.total_pages > 1 for page in pages.values()),
    )
