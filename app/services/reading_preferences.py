import asyncio
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from itertools import islice

from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.yes24 import Yes24Client
from app.core.exceptions import AppException
from app.cruds import reading_preferences as crud
from app.schemas.reading_preferences import Preferences, PreferenceGroup, TagPreferenceGroup
from app.services.book import get_book_detail
from app.services.book_metadata import get_display_metadata


UNKNOWN_CATEGORY = "UNKNOWN"
CATEGORY_ROOTS = {"국내도서", "ebook"}
DETAIL_CONCURRENCY = 4


def normalize_category(category_name: str | None) -> str:
    if not category_name:
        return UNKNOWN_CATEGORY

    parts = [part.strip() for part in category_name.split("-")]
    if len(parts) < 2 or not all(parts) or parts[0].casefold() not in CATEGORY_ROOTS:
        return UNKNOWN_CATEGORY

    category = parts[1]
    if category.casefold() in CATEGORY_ROOTS | {UNKNOWN_CATEGORY.casefold()} or not any(
        character.isalpha() for character in category
    ):
        return UNKNOWN_CATEGORY
    return category


def round_half_up(value: Decimal, precision: str) -> float:
    return float(value.quantize(Decimal(precision), rounding=ROUND_HALF_UP))


def preference_score(average: Decimal) -> float:
    return round_half_up((average - Decimal("0.5")) * 100 / Decimal("4.5"), "0.1")


@dataclass
class GroupTotals:
    name: str
    count: int = 0
    rated_count: int = 0
    rating_sum: Decimal = Decimal(0)

    def record(self, rating: Decimal | None) -> None:
        self.count += 1
        if rating is not None:
            self.rated_count += 1
            self.rating_sum += rating

    def response(self, denominator: int) -> PreferenceGroup:
        average = self.rating_sum / self.rated_count if self.rated_count else None
        return PreferenceGroup(
            name=self.name,
            count=self.count,
            percentage=round_half_up(Decimal(self.count) * 100 / denominator, "0.1"),
            rated_count=self.rated_count,
            avg_rating=round_half_up(average, "0.01") if average is not None else None,
            score=preference_score(average) if average is not None else None,
        )


async def _lookup_category(client: Yes24Client, item_id: int) -> str:
    try:
        detail = await get_display_metadata(
            client, item_id, lambda: get_book_detail(client, item_id),
        )
    except AppException as exc:
        if exc.status_code not in (404, 502, 503):
            raise
        return UNKNOWN_CATEGORY
    return normalize_category(detail.category_name)


async def _load_categories(client: Yes24Client, item_ids: list[int]) -> dict[int, str]:
    categories = {}
    unique_ids = iter(dict.fromkeys(item_ids))
    while batch := list(islice(unique_ids, DETAIL_CONCURRENCY)):
        # Wait for in-flight lookups before propagating an unexpected error.
        results = await asyncio.gather(
            *(_lookup_category(client, item_id) for item_id in batch),
            return_exceptions=True,
        )
        for item_id, result in zip(batch, results):
            if isinstance(result, BaseException):
                raise result
            categories[item_id] = result
    return categories


async def preferences(db: AsyncSession, user_id: int, client: Yes24Client) -> Preferences:
    books = await crud.completed_books(db, user_id)
    tag_rows = await crud.completed_tag_groups(db, user_id) if books else []
    # SQL results are scalar copies. Release the read transaction before external I/O.
    await db.rollback()

    category_by_item = await _load_categories(client, [item_id for item_id, _ in books])
    category_groups: dict[str, GroupTotals] = {}
    partial = False
    rated_count = 0
    for item_id, rating in books:
        name = category_by_item[item_id]
        partial |= name == UNKNOWN_CATEGORY
        key = name.casefold()
        if key not in category_groups:
            category_groups[key] = GroupTotals(name)
        category_groups[key].record(rating)
        rated_count += rating is not None

    assignment_count = sum(row[2] for row in tag_rows)
    tags = [
        TagPreferenceGroup(
            id=tag_id,
            **GroupTotals(name, count, rated, rating_sum or Decimal(0))
            .response(assignment_count).model_dump(),
        )
        for tag_id, name, count, rated, rating_sum in tag_rows
    ]
    return Preferences(
        completed_count=len(books),
        rated_count=rated_count,
        tag_assignment_count=assignment_count,
        partial=partial,
        categories=[
            group.response(len(books))
            for group in sorted(category_groups.values(), key=lambda group: (-group.count, group.name))
        ],
        tags=sorted(tags, key=lambda tag: (-tag.count, tag.name)),
    )
