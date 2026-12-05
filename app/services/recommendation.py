import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field

from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.yes24 import Yes24Client
from app.core.exceptions import AppException
from app.cruds.reading_preferences import count_rated_completed_books
from app.cruds.recommendation import library_product_ids
from app.schemas.book import BookSummary
from app.schemas.reading_preferences import PreferenceGroup, Preferences
from app.schemas.recommendation import RecommendationItem, Recommendations
from app.services.discovery import get_bestsellers
from app.services.reading_preferences import UNKNOWN_CATEGORY, normalize_category, preferences
from app.services.unified_book_search import CATEGORIES, Category, fetch_category

MIN_RATED_BOOKS = 3
GROUPS_PER_KIND = 2
CANDIDATE_CONCURRENCY = 4
SEARCH_PAGE_SIZE = 20
BESTSELLER_PAGE_SIZE = 50
POPULAR_REASON = "국내도서 베스트셀러"


@dataclass
class SearchKeyword:
    query: str
    reasons: list[str] = field(default_factory=list)


def group_priority(group: PreferenceGroup) -> tuple[float, int, int, str]:
    return (-(group.score or 0), -group.rated_count, -group.count, group.name)


def rated_categories(profile: Preferences) -> dict[str, PreferenceGroup]:
    return {
        group.name.casefold(): group
        for group in profile.categories
        if group.name.casefold() != UNKNOWN_CATEGORY.casefold()
        and group.rated_count > 0 and group.score is not None
    }


def search_keywords(
    categories: dict[str, PreferenceGroup], tags: Sequence[PreferenceGroup],
) -> list[SearchKeyword]:
    keywords: dict[str, SearchKeyword] = {}
    rated_tags = [group for group in tags if group.rated_count > 0 and group.score is not None]
    for groups, reason in (
        (categories.values(), "{name} 분야 이름으로 검색한 결과"),
        (rated_tags, "사용자가 등록한 {name} 태그를 검색한 결과"),
    ):
        for group in sorted(groups, key=group_priority)[:GROUPS_PER_KIND]:
            key = group.name.casefold()
            if key not in keywords:
                keywords[key] = SearchKeyword(group.name)
            keywords[key].reasons.append(reason.format(name=group.name))
    return list(keywords.values())


async def _search(
    client: Yes24Client, keyword: SearchKeyword, category: Category,
) -> list[BookSummary] | None:
    try:
        books, _ = await fetch_category(
            client, keyword.query, category, page=1, page_size=SEARCH_PAGE_SIZE,
            allow_duplicate_ids=True,
        )
        return books
    except AppException as exc:
        if exc.status_code not in (404, 502, 503):
            raise
        return None


async def _bestsellers(client: Yes24Client) -> list[BookSummary] | None:
    try:
        result = await get_bestsellers(client, "001", page=1, page_size=BESTSELLER_PAGE_SIZE)
        return result.items
    except AppException as exc:
        if exc.status_code not in (404, 502, 503):
            raise
        return None


async def _search_candidates(
    client: Yes24Client,
    keywords: list[SearchKeyword],
    categories: dict[str, PreferenceGroup],
    excluded: set[int],
) -> tuple[list[RecommendationItem], bool, bool]:
    requests = [(keyword, kind) for keyword in keywords for kind in CATEGORIES]
    candidates: dict[int, RecommendationItem] = {}
    succeeded = failed = False
    for start in range(0, len(requests), CANDIDATE_CONCURRENCY):
        batch = requests[start:start + CANDIDATE_CONCURRENCY]
        results = await asyncio.gather(
            *(_search(client, keyword, kind) for keyword, kind in batch),
            return_exceptions=True,
        )
        for (keyword, _), books in zip(batch, results):
            if isinstance(books, BaseException):
                raise books
            if books is None:
                failed = True
                continue
            succeeded = True
            for book in books:
                item_id = book.yes24_item_id
                if item_id in excluded:
                    continue
                if item_id not in candidates:
                    group = categories.get(normalize_category(book.category_name).casefold())
                    reasons = [f"평가한 {group.name} 분야의 도서"] if group is not None else []
                    candidates[item_id] = RecommendationItem(
                        book=book, reasons=[*reasons, *keyword.reasons],
                        score=group.score if group is not None else None,
                    )
                else:
                    reasons = candidates[item_id].reasons
                    reasons.extend(reason for reason in keyword.reasons if reason not in reasons)

    ranked = sorted(candidates.values(), key=lambda item: (item.score is None, -(item.score or 0)))
    return ranked, succeeded, failed


async def recommend(
    db: AsyncSession, user_id: int, client: Yes24Client, limit: int,
) -> Recommendations:
    excluded = await library_product_ids(db, user_id)
    if await count_rated_completed_books(db, user_id) >= MIN_RATED_BOOKS:
        # All completed books contribute to category counts used in the ranking tiebreaker.
        profile = await preferences(db, user_id, client)
        categories = rated_categories(profile)
        keywords = search_keywords(categories, profile.tags) if profile.rated_count >= MIN_RATED_BOOKS else []
        profile_partial = profile.partial
    else:
        # The popular strategy has no dependency on an external preference profile.
        await db.rollback()
        categories, keywords, profile_partial = {}, [], False
    candidates, succeeded, failed = await _search_candidates(client, keywords, categories, excluded)
    strategy = "PREFERENCE" if candidates else "POPULAR"
    items = candidates[:limit]

    if len(items) < limit:
        popular = await _bestsellers(client)
        if popular is None:
            failed = True
        else:
            succeeded = True
            excluded.update(item.book.yes24_item_id for item in items)
            for book in popular:
                if book.yes24_item_id in excluded:
                    continue
                items.append(RecommendationItem(book=book, reasons=[POPULAR_REASON], score=None))
                excluded.add(book.yes24_item_id)
                if len(items) == limit:
                    break

    if not succeeded:
        raise AppException(
            status_code=503,
            code="UPSTREAM_UNAVAILABLE",
            message="추천 도서를 조회할 수 없습니다.",
        )
    return Recommendations(strategy=strategy, partial=profile_partial or failed, items=items)
