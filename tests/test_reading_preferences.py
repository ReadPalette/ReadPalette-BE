import asyncio
from decimal import Decimal
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.clients.yes24 import Yes24Client, get_yes24_client
from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import create_access_token
from app.main import app
from app.models.user import User
from app.services import reading_preferences as service

URL = "/api/v1/statistics/preferences"


@pytest.fixture
def preferences_client(monkeypatch):
    monkeypatch.setenv("MYSQL_DATABASE", "test_db")
    monkeypatch.setenv("MYSQL_USER", "test_user")
    monkeypatch.setenv("MYSQL_PASSWORD", "test_password")
    monkeypatch.setenv("JWT_SECRET_KEY", "reading-preference-test-secret-only")
    get_settings.cache_clear()
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    try:
        with engine.begin() as connection:
            for ddl in [
                "CREATE TABLE books (id INTEGER PRIMARY KEY, yes24_item_id INTEGER)",
                "CREATE TABLE library_items (id INTEGER PRIMARY KEY, user_id INTEGER, "
                "book_id INTEGER, status TEXT, rating NUMERIC)",
                "CREATE TABLE tags (id INTEGER PRIMARY KEY, user_id INTEGER, name TEXT)",
                "CREATE TABLE library_item_tags (library_item_id INTEGER, tag_id INTEGER, "
                "user_id INTEGER, PRIMARY KEY (library_item_id, tag_id))",
            ]:
                connection.execute(text(ddl))

            db = AsyncMock()

            async def execute(statement):
                return connection.execute(statement)

            db.execute.side_effect = execute
            upstream = AsyncMock()

            async def handle(request):
                db.rollback.assert_awaited()
                return await upstream(request)

            async def override_db():
                yield db

            async def mock_yes24():
                async with httpx.AsyncClient(
                    base_url="https://example.test/",
                    headers={"X-Api-Key": "synthetic-test-key"},
                    transport=httpx.MockTransport(handle),
                ) as client:
                    yield Yes24Client(client)

            app.dependency_overrides[get_db] = override_db
            app.dependency_overrides[get_yes24_client] = mock_yes24
            monkeypatch.setattr(
                "app.dependencies.auth.get_user_by_id",
                AsyncMock(side_effect=lambda db, user_id: User(id=user_id)),
            )
            with TestClient(app, raise_server_exceptions=False) as client:
                yield client, connection, db, upstream
    finally:
        app.dependency_overrides.pop(get_db)
        app.dependency_overrides.pop(get_yes24_client)
        get_settings.cache_clear()
        engine.dispose()


def headers(user_id=1):
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def seed(connection):
    for statement in [
        "INSERT INTO books VALUES (1,101),(2,102),(3,103),(4,104),(5,105),(6,106),(7,107)",
        "INSERT INTO library_items VALUES (1,1,1,'COMPLETED',0.5),(2,1,2,'COMPLETED',0.5),"
        "(3,1,3,'COMPLETED',1),(4,1,4,'COMPLETED',NULL),(5,1,5,'READING',5),"
        "(6,1,6,'WANT_TO_READ',5),(7,2,7,'COMPLETED',5)",
        "INSERT INTO tags VALUES (1,1,'SF'),(2,1,'미평가'),(3,1,'제외'),(4,2,'다른 사용자')",
        "INSERT INTO library_item_tags VALUES (1,1,1),(2,1,1),(3,1,1),(4,2,1),"
        "(5,3,1),(6,3,1),(7,4,2),(1,3,1),(1,4,1),(2,2,2)",
    ]:
        connection.execute(text(statement))


def detail(request, category):
    assert request.url.path == "/goods/itemDetail"
    return httpx.Response(200, json={
        "success": True,
        "data": {"items": [{
            "itemId": int(request.url.params["query"]), "title": "합성 도서",
            "goodsSortNm": category, "starScore": 9.9,
        }]},
    })


def test_empty_user(preferences_client):
    client, connection, db, upstream = preferences_client
    seed(connection)
    response = client.get(URL, headers=headers(3))
    assert response.status_code == 200
    assert response.json() == {
        "completed_count": 0, "rated_count": 0, "tag_assignment_count": 0,
        "partial": False, "categories": [], "tags": [],
    }
    db.rollback.assert_awaited_once()
    upstream.assert_not_awaited()


def test_complete_groups_use_distinct_denominators_and_unrounded_average(preferences_client):
    client, connection, _, upstream = preferences_client
    seed(connection)
    paths = {101: "국내도서-SF", 102: " eBOOK - sf - 모험 ", 103: "국내도서-SF", 104: "국내도서-과학"}
    upstream.side_effect = lambda request: detail(request, paths[int(request.url.params["query"])])
    response = client.get(URL, headers=headers())
    assert response.status_code == 200
    assert response.json() == {
        "completed_count": 4, "rated_count": 3, "tag_assignment_count": 5, "partial": False,
        "categories": [
            {"name": "SF", "count": 3, "percentage": 75.0, "rated_count": 3,
             "avg_rating": 0.67, "score": 3.7},
            {"name": "과학", "count": 1, "percentage": 25.0, "rated_count": 0,
             "avg_rating": None, "score": None},
        ],
        "tags": [
            {"id": 1, "name": "SF", "count": 3, "percentage": 60.0, "rated_count": 3,
             "avg_rating": 0.67, "score": 3.7},
            {"id": 2, "name": "미평가", "count": 1, "percentage": 20.0, "rated_count": 0,
             "avg_rating": None, "score": None},
            {"id": 3, "name": "제외", "count": 1, "percentage": 20.0, "rated_count": 1,
             "avg_rating": 0.5, "score": 0.0},
        ],
    }
    assert {int(call.args[0].url.params["query"]) for call in upstream.await_args_list} == set(paths)


@pytest.mark.parametrize("last_category", ["국내도서-과학", None, "unavailable"])
def test_missing_and_unavailable_categories_keep_ratings_and_tags(preferences_client, last_category):
    client, connection, _, upstream = preferences_client
    seed(connection)

    def handler(request):
        item_id = int(request.url.params["query"])
        if item_id == 101:
            return httpx.Response(404, json={"success": False, "errorCode": "GOODS_001"})
        if item_id == 102:
            return httpx.Response(502, text="invalid json")
        if item_id == 103 or last_category == "unavailable":
            return httpx.Response(503)
        return detail(request, last_category)

    upstream.side_effect = handler
    response = client.get(URL, headers=headers())
    assert response.status_code == 200
    body = response.json()
    assert body["partial"] is True
    assert (body["completed_count"], body["rated_count"], body["tag_assignment_count"]) == (4, 3, 5)
    known = last_category == "국내도서-과학"
    assert body["categories"][0] == {
        "name": "UNKNOWN", "count": 3 if known else 4, "percentage": 75.0 if known else 100.0,
        "rated_count": 3, "avg_rating": 0.67, "score": 3.7,
    }
    assert len(body["categories"]) == (2 if known else 1)
    assert body["tags"][0]["score"] == 3.7


def test_untagged_books_do_not_add_to_tag_denominator(preferences_client):
    client, connection, _, upstream = preferences_client
    seed(connection)
    connection.execute(text("DELETE FROM library_item_tags WHERE library_item_id=4"))
    upstream.side_effect = lambda request: detail(request, "국내도서-과학")
    response = client.get(URL, headers=headers())
    assert response.status_code == 200
    body = response.json()
    assert (body["completed_count"], body["tag_assignment_count"]) == (4, 4)
    assert [tag["percentage"] for tag in body["tags"]] == [75.0, 25.0]


def test_isolation_and_fewer_than_three_reviews(preferences_client):
    client, connection, _, upstream = preferences_client
    seed(connection)
    upstream.side_effect = lambda request: detail(request, "eBook-과학")
    response = client.get(URL, headers=headers(2))
    assert response.status_code == 200
    body = response.json()
    assert (body["completed_count"], body["rated_count"], body["tag_assignment_count"]) == (1, 1, 1)
    assert body["categories"][0]["score"] == 100.0
    assert body["tags"][0]["id"] == 4
    assert upstream.await_args.args[0].url.params["query"] == "107"

    connection.execute(text("UPDATE library_items SET rating=NULL WHERE id=7"))
    body = client.get(URL, headers=headers(2)).json()
    assert body["rated_count"] == 0
    for group in [*body["categories"], *body["tags"]]:
        assert group["rated_count"] == 0 and group["avg_rating"] is None and group["score"] is None


@pytest.mark.parametrize("authorization", [{}, {"Authorization": "Bearer invalid"}])
def test_requires_jwt(preferences_client, authorization):
    client, _, db, upstream = preferences_client
    response = client.get(URL, headers=authorization)
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    db.execute.assert_not_awaited()
    upstream.assert_not_awaited()


def test_unexpected_error_uses_common_handler(preferences_client):
    client, connection, _, upstream = preferences_client
    seed(connection)
    upstream.side_effect = RuntimeError("synthetic internal error")
    response = client.get(URL, headers=headers())
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "INTERNAL_ERROR"


@pytest.mark.asyncio
async def test_external_concurrency_and_request_local_deduplication(monkeypatch):
    active = peak = 0
    gate = asyncio.Event()

    async def lookup(client, item_id):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        if active == 4:
            gate.set()
        await gate.wait()
        active -= 1
        return "과학"

    mock = AsyncMock(side_effect=lookup)
    monkeypatch.setattr(service, "_lookup_category", mock)
    item_ids = [*range(1, 241), 1, 2, 3]
    categories = await asyncio.wait_for(service._load_categories(None, item_ids), timeout=2)
    assert peak == 4
    assert len(categories) == mock.await_count == 240
    await service._load_categories(None, [1])
    assert mock.await_count == 241


@pytest.mark.parametrize("category", [None, "국내도서", "eBook-", "국내도서- -소설", "과학", "기타-소설", "국내도서-001"])
def test_ambiguous_category_is_unknown(category):
    assert service.normalize_category(category) == service.UNKNOWN_CATEGORY


def test_half_up_rounding_at_exact_ties():
    group = service.GroupTotals("정밀도", 4, 4, Decimal("2.5")).response(128)
    assert group.avg_rating == 0.63
    assert group.percentage == 3.1
    assert service.GroupTotals("비율", 1).response(32).percentage == 3.1
    assert service.GroupTotals("비율", 2).response(32).percentage == 6.3
    assert service.preference_score(Decimal("0.50225")) == 0.1
