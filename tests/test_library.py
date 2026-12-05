from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

from app.clients.yes24 import get_yes24_client
from app.core.database import get_db
from app.core.exceptions import AppException
from app.dependencies.auth import get_current_user
from app.main import app
from app.models.library_item import ReadingStatus
from app.schemas.book import BookDetail
from app.services import library as service


LIBRARY_URL = "/api/v1/library"

USER_ID = 1

ITEM_ID = 10

PRODUCT_ID = 90926731


def make_book():
    return SimpleNamespace(
        id=1,
        yes24_item_id=PRODUCT_ID,
        isbn13="9788954442688",
    )


def make_detail():
    return BookDetail(
        yes24_item_id=PRODUCT_ID,
        isbn13="9788954442688",
        title="테스트 도서",
        total_pages=300,
        product_url=(
            "https://www.yes24.com/product/goods/"
            f"{PRODUCT_ID}"
        ),
    )


def make_library_item(
    status=ReadingStatus.WANT_TO_READ,
    current_page=0,
    started_at=None,
    finished_at=None,
    reading_format=None,
):
    now = datetime(2026, 12, 3, 5, 0, 0)

    return SimpleNamespace(
        id=ITEM_ID,
        user_id=USER_ID,
        book_id=1,
        status=status,
        reading_format=reading_format,
        tags=[],
        current_page=current_page,
        started_at=started_at,
        finished_at=finished_at,
        rating=None,
        review=None,
        created_at=now,
        updated_at=now,
    )


@pytest.fixture
def library_client(monkeypatch):

    db = AsyncMock()

    yes24 = object()

    book = make_book()

    async def create_item(**kwargs):
        return make_library_item(
            status=kwargs["status"],
            reading_format=kwargs["reading_format"],
            current_page=kwargs["current_page"],
            started_at=kwargs["started_at"],
            finished_at=kwargs["finished_at"],
        )

    monkeypatch.setattr(
        service.crud,
        "find_duplicate",
        AsyncMock(return_value=None),
    )

    monkeypatch.setattr(
        service.crud,
        "upsert_book",
        AsyncMock(return_value=book),
    )

    monkeypatch.setattr(
        service.crud,
        "create_library_item",
        AsyncMock(side_effect=create_item),
    )

    monkeypatch.setattr(
        service.crud,
        "get_owned_item",
        AsyncMock(
            return_value=(
                make_library_item(),
                book,
            )
        ),
    )

    monkeypatch.setattr(
        service.crud,
        "list_owned_items",
        AsyncMock(
            return_value=(
                [
                    (
                        make_library_item(),
                        book,
                    )
                ],
                1,
            )
        ),
    )

    monkeypatch.setattr(
        service,
        "get_book_detail",
        AsyncMock(return_value=make_detail()),
    )

    previous_overrides = (
        app.dependency_overrides.copy()
    )

    app.dependency_overrides[get_db] = (
        lambda: db
    )

    app.dependency_overrides[
        get_current_user
    ] = lambda: SimpleNamespace(
        id=USER_ID
    )

    app.dependency_overrides[
        get_yes24_client
    ] = lambda: yes24

    try:
        with TestClient(app) as client:
            yield client, db

    finally:
        app.dependency_overrides.clear()

        app.dependency_overrides.update(
            previous_overrides
        )


@pytest.mark.parametrize(
    "status, expected_page, expected_progress",
    [
        ("WANT_TO_READ", 0, 0.0),
        ("READING", 0, 0.0),
        ("COMPLETED", 300, 100.0),
    ],
)
def test_register_library(
    library_client,
    status,
    expected_page,
    expected_progress,
):
    client, db = library_client

    response = client.post(
        LIBRARY_URL,
        json={
            "yes24_item_id": PRODUCT_ID,
            "status": status,
        },
    )

    assert response.status_code == 201

    data = response.json()

    assert data["yes24_item_id"] == PRODUCT_ID

    assert data["status"] == status
    assert data["reading_format"] is None

    assert data["current_page"] == expected_page

    assert data["progress_percent"] == (
        expected_progress
    )

    assert data["metadata_status"] == "AVAILABLE"

    assert data["book"]["title"] == "테스트 도서"

    assert data["tags"] == []

    if status == "WANT_TO_READ":
        assert data["started_at"] is None
        assert data["finished_at"] is None

    elif status == "READING":
        assert data["started_at"] is not None
        assert data["finished_at"] is None

    else:
        assert data["started_at"] is not None
        assert data["finished_at"] is not None

    db.commit.assert_awaited_once()


def test_register_duplicate(library_client):

    client, db = library_client

    service.crud.find_duplicate.return_value = (
        ITEM_ID
    )

    response = client.post(
        LIBRARY_URL,
        json={
            "yes24_item_id": PRODUCT_ID,
        },
    )

    assert response.status_code == 409

    assert response.json()["error"]["code"] == (
        "LIBRARY_ITEM_EXISTS"
    )

    service.get_book_detail.assert_not_awaited()

    db.commit.assert_not_awaited()


def test_register_missing_book(library_client):

    client, db = library_client

    service.get_book_detail.side_effect = (
        AppException(
            status_code=404,
            code="NOT_FOUND",
            message="존재하지 않는 도서입니다.",
        )
    )

    response = client.post(
        LIBRARY_URL,
        json={
            "yes24_item_id": PRODUCT_ID,
        },
    )

    assert response.status_code == 404

    service.crud.upsert_book.assert_not_awaited()

    db.commit.assert_not_awaited()


def test_library_requires_auth(library_client):

    client, _ = library_client

    app.dependency_overrides.pop(
        get_current_user
    )

    response = client.get(LIBRARY_URL)

    assert response.status_code == 401

    assert response.headers[
        "WWW-Authenticate"
    ] == "Bearer"


@pytest.mark.parametrize(
    "body",
    [
        {"yes24_item_id": 0},
        {
            "yes24_item_id": PRODUCT_ID,
            "status": "INVALID",
        },
        {
            "yes24_item_id": PRODUCT_ID,
            "user_id": 999,
        },
    ],
)
def test_register_invalid_input(
    library_client,
    body,
):
    client, db = library_client

    response = client.post(
        LIBRARY_URL,
        json=body,
    )

    assert response.status_code == 422

    service.crud.upsert_book.assert_not_awaited()

    db.commit.assert_not_awaited()


def test_library_detail(library_client):

    client, db = library_client

    response = client.get(
        f"{LIBRARY_URL}/{ITEM_ID}"
    )

    assert response.status_code == 200

    assert response.json()["id"] == ITEM_ID

    service.crud.get_owned_item.assert_awaited_once_with(
        db=db,
        user_id=USER_ID,
        item_id=ITEM_ID,
    )


def test_library_detail_not_owned(library_client):

    client, _ = library_client

    service.crud.get_owned_item.return_value = (
        None
    )

    response = client.get(
        f"{LIBRARY_URL}/{ITEM_ID}"
    )

    assert response.status_code == 404

    service.get_book_detail.assert_not_awaited()


def test_library_metadata_unavailable(
    library_client,
):
    client, _ = library_client

    service.get_book_detail.side_effect = (
        AppException(
            status_code=503,
            code="UPSTREAM_UNAVAILABLE",
            message="외부 API 연결 실패",
        )
    )

    response = client.get(
        f"{LIBRARY_URL}/{ITEM_ID}"
    )

    assert response.status_code == 200

    data = response.json()

    assert data["id"] == ITEM_ID

    assert data["metadata_status"] == (
        "UNAVAILABLE"
    )

    assert data["book"] is None

    assert data["total_pages"] is None

    assert data["progress_percent"] is None


def test_library_list(library_client):

    client, db = library_client

    response = client.get(
        LIBRARY_URL,
        params={
            "status": "WANT_TO_READ",
            "page": 1,
            "page_size": 5,
            "sort": "created_desc",
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert len(data["items"]) == 1

    assert data["total_count"] == 1

    assert data["total_pages"] == 1

    assert data["page_size"] == 5

    service.crud.list_owned_items.assert_awaited_once_with(
        db=db,
        user_id=USER_ID,
        status=ReadingStatus.WANT_TO_READ,
        page=1,
        page_size=5,
        sort="created_desc",
        tag_id=None,
    )


def test_library_tag_filter_not_owned(library_client, monkeypatch):
    client, _ = library_client
    monkeypatch.setattr(service.tag_crud, "get_owned_tag", AsyncMock(return_value=None))
    response = client.get(LIBRARY_URL, params={"tag_id": 1})
    assert response.status_code == 404
    service.crud.list_owned_items.assert_not_awaited()


def test_register_duplicate_race(library_client):

    client, db = library_client

    service.crud.create_library_item.side_effect = (
        IntegrityError(
            None,
            None,
            Exception(
                1062,
                "Duplicate entry for key "
                "'uq_library_items_user_book'",
            ),
        )
    )

    response = client.post(
        LIBRARY_URL,
        json={
            "yes24_item_id": PRODUCT_ID,
        },
    )

    assert response.status_code == 409

    # End the read transaction before lookup and roll back the duplicate insert.
    assert db.rollback.await_count == 2

    db.commit.assert_not_awaited()