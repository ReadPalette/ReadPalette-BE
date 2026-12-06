import asyncio

import httpx
import pytest
from sqlalchemy import text

from app.schemas.reading_preferences import PreferenceGroup, Preferences, TagPreferenceGroup
from app.services import recommendation as service
from tests.test_reading_preferences import headers, preferences_client

URL = "/api/v1/recommendations"


@pytest.fixture
def recommendation_client(preferences_client):
    client, connection, db, upstream = preferences_client

    async def scalars(statement):
        return connection.scalars(statement)

    db.scalars.side_effect = scalars
    connection.execute(text("INSERT INTO books VALUES (1,101),(2,102),(3,103),(4,104)"))
    connection.execute(text(
        "INSERT INTO library_items VALUES (1,1,1,'WANT_TO_READ',NULL),"
        "(2,1,2,'READING',NULL),(3,1,3,'COMPLETED',5),(4,2,4,'COMPLETED',5)"
    ))
    return client, db, upstream


def group(name, score, rated=1, count=1):
    return PreferenceGroup(
        name=name, score=score, rated_count=rated, count=count, percentage=25, avg_rating=None,
    )


def tag(tag_id, name, score, rated=1, count=1):
    return TagPreferenceGroup(id=tag_id, **group(name, score, rated, count).model_dump())


def set_profile(monkeypatch, *, rated_count=3, categories=(), tags=(), partial=False):
    async def preferences(db, user_id, client):
        await db.rollback()
        return Preferences(
            completed_count=rated_count, rated_count=rated_count, tag_assignment_count=0,
            partial=partial, categories=list(categories), tags=list(tags),
        )

    async def count_rated_completed_books(db, user_id):
        return rated_count

    monkeypatch.setattr(service, "preferences", preferences)
    monkeypatch.setattr(service, "count_rated_completed_books", count_rated_completed_books)


def book(item_id, category=None):
    return {"itemId": item_id, "title": "같은 제목의 합성 도서", "goodsSortNm": category}


def response(request, books):
    return httpx.Response(200, json={"success": True, "data": {
        "items": books, "totalCount": len(books), "currentPage": int(request.url.params["page"]),
        "pageSize": int(request.url.params["pageSize"]),
    }})


def domestic_category():
    return httpx.Response(200, json={"success": True, "data": {"data": [{
        "categoryId": "001", "categoryName": "국내도서", "categoryFullPath": "국내도서",
        "categoryUrl": "https://www.yes24.com/product/category/display/001",
    }]}})


@pytest.mark.parametrize("rated_count", [0, 1, 2, 3])
def test_popular_default_limit_and_excludes_all_library_states(
    recommendation_client, monkeypatch, rated_count,
):
    client, _, upstream = recommendation_client
    set_profile(monkeypatch, rated_count=rated_count, categories=(
        group("UNKNOWN", 100),
        group("미평가", None, rated=0),
        *([group("소설", 100)] if rated_count < 3 else []),
    ))

    def handler(request):
        if request.url.path == "/category/list":
            return domestic_category()
        assert request.url.path == "/category/bestseller"
        assert request.url.params["categoryId"] == "001"
        return response(request, [book(item_id) for item_id in range(101, 117)])

    upstream.side_effect = handler
    result = client.get(URL, headers=headers())
    assert result.status_code == 200
    body = result.json()
    assert body["strategy"] == "POPULAR" and body["partial"] is False
    assert [item["book"]["yes24_item_id"] for item in body["items"]] == list(range(104, 114))
    assert all(item["score"] is None and item["reason"] == item["reasons"][0] for item in body["items"])
    assert upstream.await_count == 2

    other = client.get(URL, params={"limit": 3}, headers=headers(2)).json()
    assert [item["book"]["yes24_item_id"] for item in other["items"]] == [101, 102, 103]


def test_keyword_priority_and_deduplication():
    categories = {
        item.name.casefold(): item for item in [
            group("Top", 99), group("B", 80, 2, 5), group("A", 80, 2, 5),
            group("C", 80, 2, 4), group("D", 80, 1, 9),
        ]
    }
    keywords = service.search_keywords(categories, [
        tag(1, "top", 90), tag(2, "두 번째", 70), tag(3, "제외", 60), tag(4, "미평가", None, 0),
    ])
    assert [keyword.query for keyword in keywords] == ["Top", "A", "두 번째"]
    assert len(keywords[0].reasons) == 2
    assert [item.name for item in sorted(categories.values(), key=service.group_priority)] == [
        "Top", "A", "B", "C", "D",
    ]


def test_preference_scores_reasons_deduplication_partial_and_supplement(
    recommendation_client, monkeypatch,
):
    client, _, upstream = recommendation_client
    set_profile(monkeypatch, partial=True, categories=[
        group("SF", 90), group("과학", 0), group("UNKNOWN", 100), group("역사", None, 0),
    ], tags=[tag(1, "공상", 75)])
    pages = {
        ("SF", "BOOK"): [book(103), book(201, "국내도서-과학"), book(202, "국내도서-역사"),
                         book(203, "EBOOK-sf"), book(203, "EBOOK-sf")],
        ("과학", "BOOK"): [book(204, "국내도서-SF"), book(205, "국내도서-알수없음")],
        ("공상", "EBOOK"): [book(203, "EBOOK-sf"), book(202, "국내도서-역사"), book(206, "UNKNOWN")],
    }

    def handler(request):
        if request.url.path == "/category/list":
            return domestic_category()
        if request.url.path == "/category/bestseller":
            return response(request, [book(101), book(203), book(207, "국내도서-SF"), book(207)])
        key = (request.url.params["query"], request.url.params["category"])
        if key == ("SF", "EBOOK"):
            return httpx.Response(503)
        return response(request, pages.get(key, []))

    upstream.side_effect = handler
    result = client.get(URL, params={"limit": 20}, headers=headers())
    assert result.status_code == 200
    body = result.json()
    assert body["strategy"] == "PREFERENCE" and body["partial"] is True
    assert [item["book"]["yes24_item_id"] for item in body["items"]] == [203, 204, 201, 202, 205, 206, 207]
    assert [item["score"] for item in body["items"]] == [90, 90, 0, None, None, None, None]
    for item in body["items"]:
        assert item["reason"] == item["reasons"][0]
        assert len(set(item["reasons"])) == len(item["reasons"])
    assert "사용자가 등록한 공상 태그를 검색한 결과" in body["items"][0]["reasons"]
    assert all("분야의 도서" not in reason for reason in body["items"][3]["reasons"])
    assert body["items"][-1]["reasons"] == ["국내도서 베스트셀러"]
    assert upstream.await_count == 8


@pytest.mark.parametrize("search_fails,popular_fails,expected_status,partial", [
    (False, False, 200, False), (True, False, 200, True),
    (False, True, 200, True), (True, True, 503, None),
])
def test_empty_success_distinguished_from_total_failure(
    recommendation_client, monkeypatch, search_fails, popular_fails, expected_status, partial,
):
    client, _, upstream = recommendation_client
    set_profile(monkeypatch, categories=[group("소설", 50)])

    def handler(request):
        if request.url.path == "/category/list":
            return domestic_category()
        fails = search_fails if request.url.path == "/goods/itemList" else popular_fails
        return httpx.Response(503) if fails else response(request, [])

    upstream.side_effect = handler
    result = client.get(URL, headers=headers())
    assert result.status_code == expected_status
    if expected_status == 200:
        assert result.json() == {"strategy": "POPULAR", "partial": partial, "items": []}
    else:
        assert result.json()["error"]["code"] == "UPSTREAM_UNAVAILABLE"


def test_only_popular_candidates_after_exclusions_propagate_profile_partial(
    recommendation_client, monkeypatch,
):
    client, _, upstream = recommendation_client
    set_profile(monkeypatch, categories=[group("소설", 90)], partial=True)

    def handler(request):
        if request.url.path == "/category/list":
            return domestic_category()
        return response(request, [book(101)] if request.url.path == "/goods/itemList" else [book(301)])

    upstream.side_effect = handler
    body = client.get(URL, params={"limit": 1}, headers=headers()).json()
    assert body["strategy"] == "POPULAR" and body["partial"] is True
    assert body["items"][0]["book"]["yes24_item_id"] == 301
    assert body["items"][0]["score"] is None


def test_candidate_concurrency_and_call_budget(recommendation_client, monkeypatch):
    client, _, upstream = recommendation_client
    set_profile(monkeypatch, categories=[group("A", 80), group("B", 70), group("C", 60)],
                tags=[tag(1, "D", 90), tag(2, "E", 50), tag(3, "F", 40)])
    active = peak = 0
    gate = asyncio.Event()
    searches = []

    async def handler(request):
        nonlocal active, peak
        if request.url.path == "/category/list":
            return domestic_category()
        assert request.url.params["page"] == "1"
        if request.url.path == "/goods/itemList":
            searches.append((request.url.params["query"], request.url.params["category"]))
            assert request.url.params["pageSize"] == "20"
            active += 1
            peak = max(peak, active)
            if active == 4:
                gate.set()
            await asyncio.wait_for(gate.wait(), timeout=2)
            active -= 1
        else:
            assert request.url.params["pageSize"] == "50"
        return response(request, [])

    upstream.side_effect = handler
    result = client.get(URL, headers=headers())
    assert result.status_code == 200
    assert peak == 4
    assert searches == [(word, kind) for word in ("A", "B", "D", "E") for kind in ("BOOK", "EBOOK")]
    assert upstream.await_count == 10


@pytest.mark.parametrize("limit", [0, 21, "bad"])
def test_invalid_limit(recommendation_client, limit):
    client, _, upstream = recommendation_client
    assert client.get(URL, params={"limit": limit}, headers=headers()).status_code == 422
    upstream.assert_not_awaited()


@pytest.mark.parametrize("authorization", [{}, {"Authorization": "Bearer invalid"}])
def test_requires_jwt(recommendation_client, authorization):
    client, db, upstream = recommendation_client
    result = client.get(URL, headers=authorization)
    assert result.status_code == 401
    assert result.headers["WWW-Authenticate"] == "Bearer"
    db.scalars.assert_not_awaited()
    upstream.assert_not_awaited()


def test_unexpected_failure_uses_common_internal_error(recommendation_client):
    client, _, upstream = recommendation_client
    upstream.side_effect = RuntimeError("synthetic fault")
    result = client.get(URL, headers=headers())
    assert result.status_code == 500
    assert result.json()["error"]["code"] == "INTERNAL_ERROR"


def test_enough_candidates_survive_one_product_type_failure(recommendation_client, monkeypatch):
    client, _, upstream = recommendation_client
    set_profile(monkeypatch, categories=[group("과학", 80)])

    def handler(request):
        assert request.url.path == "/goods/itemList"
        if request.url.params["category"] == "BOOK":
            return httpx.Response(503)
        return response(request, [book(201, "eBook-과학")])

    upstream.side_effect = handler
    result = client.get(URL, params={"limit": 1}, headers=headers())
    assert result.status_code == 200
    body = result.json()
    assert body["strategy"] == "PREFERENCE" and body["partial"] is True
    assert body["items"][0]["score"] == 80.0
    assert upstream.await_count == 2


@pytest.mark.parametrize("unrated", [0, 48, 238])
def test_real_rating_count_below_threshold_skips_all_completed_detail_lookups(
    recommendation_client, preferences_client, unrated,
):
    client, db, upstream = recommendation_client
    _, connection, _, _ = preferences_client
    # The fixture already has one rated completed book for each of two users.
    connection.execute(text("INSERT INTO books VALUES (5,105)"))
    connection.execute(text("INSERT INTO library_items VALUES (5,1,5,'COMPLETED',4)"))
    for item_id in range(6, 6 + unrated):
        connection.execute(text("INSERT INTO books VALUES (:id,:product)"),
                           {"id": item_id, "product": 1000 + item_id})
        connection.execute(text("INSERT INTO library_items VALUES (:id,1,:id,'COMPLETED',NULL)"),
                           {"id": item_id})

    def handler(request):
        if request.url.path == "/category/list":
            return domestic_category()
        assert request.url.path == "/category/bestseller"
        db.rollback.assert_awaited()
        return response(request, [book(101), book(302)])

    upstream.side_effect = handler
    body = client.get(URL, params={"limit": 1}, headers=headers()).json()
    assert body["strategy"] == "POPULAR"
    assert body["partial"] is False
    assert [item["book"]["yes24_item_id"] for item in body["items"]] == [302]
    assert upstream.await_count == 2


def test_partial_popular_profile_below_threshold_reflects_only_attempted_sources(
    recommendation_client,
):
    client, _, upstream = recommendation_client
    upstream.return_value = httpx.Response(503)
    failed = client.get(URL, headers=headers())
    assert failed.status_code == 503
    assert [call.args[0].url.path for call in upstream.await_args_list] == ["/category/list"]
