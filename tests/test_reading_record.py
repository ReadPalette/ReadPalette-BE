from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, call

import pytest

from fastapi.testclient import TestClient

from app.clients.yes24 import get_yes24_client
from app.core.database import get_db
from app.core.exceptions import AppException
from app.dependencies.auth import get_current_user
from app.main import app
from app.models.library_item import ReadingStatus
from app.schemas.book import BookDetail
from app.services import reading_record as service


USER_ID = 1
ITEM_ID = 10
PRODUCT_ID = 90926731

RECORD_URL = f"/api/v1/library/{ITEM_ID}"

STARTED_AT = datetime(2026, 12, 1, 5, 0)
FINISHED_AT = datetime(2026, 12, 2, 5, 0)


def make_detail():
    return BookDetail(
        yes24_item_id=PRODUCT_ID,
        title="테스트 도서",
        total_pages=300,
        product_url=(
            "https://www.yes24.com/product/goods/"
            f"{PRODUCT_ID}"
        ),
    )


def make_item(status):
    status = ReadingStatus(status)

    current_page = {
        ReadingStatus.WANT_TO_READ: 0,
        ReadingStatus.READING: 120,
        ReadingStatus.COMPLETED: 300,
    }[status]

    return SimpleNamespace(
        id=ITEM_ID,
        user_id=USER_ID,
        book_id=1,
        status=status,
        reading_format="EBOOK",
        tags=[],
        current_page=current_page,
        rating=Decimal("4.5"),
        review="기존 독서 감상평",
        started_at=(
            None
            if status == ReadingStatus.WANT_TO_READ
            else STARTED_AT
        ),
        finished_at=(
            FINISHED_AT
            if status == ReadingStatus.COMPLETED
            else None
        ),
        created_at=STARTED_AT,
        updated_at=STARTED_AT,
    )


@pytest.fixture
def record_client(monkeypatch):

    db = AsyncMock()

    book = SimpleNamespace(
        id=1,
        yes24_item_id=PRODUCT_ID,
    )

    item = make_item("READING")

    monkeypatch.setattr(
        service.crud,
        "get_owned_item_for_update",
        AsyncMock(return_value=(item, book)),
    )

    monkeypatch.setattr(
        service.crud,
        "delete_owned_item",
        AsyncMock(return_value=True),
    )

    monkeypatch.setattr(
        service,
        "get_book_detail",
        AsyncMock(return_value=make_detail()),
    )

    monkeypatch.setattr(
        service,
        "fetch_optional_metadata",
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
        id=USER_ID,
    )

    app.dependency_overrides[
        get_yes24_client
    ] = lambda: object()

    try:
        with TestClient(app) as client:
            yield client, db, book

    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(
            previous_overrides,
        )


@pytest.mark.parametrize(
    "old_status,new_status,expected_page",
    [
        ("WANT_TO_READ", "READING", 0),
        ("WANT_TO_READ", "COMPLETED", 300),
        ("READING", "WANT_TO_READ", 0),
        ("READING", "COMPLETED", 300),
        ("COMPLETED", "READING", 300),
        ("COMPLETED", "WANT_TO_READ", 0),
    ],
)
def test_update_status(
    record_client,
    old_status,
    new_status,
    expected_page,
):
    client, db, book = record_client

    item = make_item(old_status)

    service.crud.get_owned_item_for_update.return_value = (
        item,
        book,
    )

    response = client.patch(
        RECORD_URL,
        json={"status": new_status},
    )

    assert response.status_code == 200

    data = response.json()

    assert data["status"] == new_status
    assert data["current_page"] == expected_page

    # 기존 별점과 감상평 유지
    assert data["rating"] == 4.5
    assert data["review"] == "기존 독서 감상평"

    if new_status == "WANT_TO_READ":
        assert data["started_at"] is None
        assert data["finished_at"] is None

    elif new_status == "READING":
        assert data["started_at"] is not None
        assert data["finished_at"] is None

    else:
        assert data["started_at"] is not None
        assert data["finished_at"] is not None
        assert data["progress_percent"] == 100.0

    db.flush.assert_awaited_once()
    db.commit.assert_awaited_once()

    expected = call(db=db, user_id=USER_ID, item_id=ITEM_ID)
    assert service.crud.get_owned_item_for_update.await_args_list == (
        [expected, expected] if new_status == "COMPLETED" else [expected]
    )



def test_same_status_keeps_finished_at(
    record_client,
):
    client, db, book = record_client

    item = make_item("COMPLETED")

    service.crud.get_owned_item_for_update.return_value = (
        item,
        book,
    )

    response = client.patch(
        RECORD_URL,
        json={"status": "COMPLETED"},
    )

    assert response.status_code == 200

    assert item.finished_at == FINISHED_AT
    assert item.started_at == STARTED_AT
    assert item.current_page == 300

    db.flush.assert_not_awaited()

    service.get_book_detail.assert_not_awaited()


def test_complete_without_total_pages(
    record_client,
):
    client, db, _ = record_client

    detail = make_detail()
    detail.total_pages = None

    service.get_book_detail.return_value = (
        detail
    )

    response = client.patch(
        RECORD_URL,
        json={"status": "COMPLETED"},
    )

    assert response.status_code == 200

    data = response.json()

    assert data["current_page"] == 120
    assert data["total_pages"] is None
    assert data["progress_percent"] == 100.0

    db.commit.assert_awaited_once()


@pytest.mark.parametrize(
    "upstream_status",
    [404, 502, 503],
)
def test_complete_upstream_failure(
    record_client,
    upstream_status,
):
    client, db, book = record_client

    item = make_item("READING")

    service.crud.get_owned_item_for_update.return_value = (
        item,
        book,
    )

    service.get_book_detail.side_effect = (
        AppException(
            status_code=upstream_status,
            code="UPSTREAM_ERROR",
            message="외부 API 오류",
        )
    )

    response = client.patch(
        RECORD_URL,
        json={"status": "COMPLETED"},
    )

    assert response.status_code == 503

    assert response.json()["error"]["code"] == (
        "UPSTREAM_UNAVAILABLE"
    )

    assert item.status == ReadingStatus.READING
    assert item.current_page == 120
    assert item.finished_at is None

    assert db.rollback.await_count == 2
    db.commit.assert_not_awaited()


def test_update_without_optional_metadata(
    record_client,
):
    client, db, _ = record_client

    service.fetch_optional_metadata.return_value = (
        None
    )

    response = client.patch(
        RECORD_URL,
        json={"status": "WANT_TO_READ"},
    )

    assert response.status_code == 200

    data = response.json()

    assert data["status"] == "WANT_TO_READ"
    assert data["current_page"] == 0
    assert data["book"] is None
    assert data["metadata_status"] == "UNAVAILABLE"

    db.commit.assert_awaited_once()


def test_update_not_owned(record_client):

    client, db, _ = record_client

    service.crud.get_owned_item_for_update.return_value = (
        None
    )

    response = client.patch(
        RECORD_URL,
        json={"status": "COMPLETED"},
    )

    assert response.status_code == 404

    service.get_book_detail.assert_not_awaited()

    db.commit.assert_not_awaited()


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"status": "INVALID"},
        {
            "status": "READING",
            "current_page": 100,
        },
    ],
)
def test_update_invalid_input(
    record_client,
    body,
):
    client, db, _ = record_client

    response = client.patch(
        RECORD_URL,
        json=body,
    )

    assert response.status_code == 422

    service.crud.get_owned_item_for_update.assert_not_awaited()

    db.commit.assert_not_awaited()


def test_delete_success(record_client):

    client, db, _ = record_client

    response = client.delete(RECORD_URL)

    assert response.status_code == 204
    assert response.content == b""

    service.crud.delete_owned_item.assert_awaited_once_with(
        db=db,
        user_id=USER_ID,
        item_id=ITEM_ID,
    )

    db.commit.assert_awaited_once()


def test_delete_not_owned(record_client):

    client, db, _ = record_client

    service.crud.delete_owned_item.return_value = (
        False
    )

    response = client.delete(RECORD_URL)

    assert response.status_code == 404

    db.rollback.assert_awaited_once()
    db.commit.assert_not_awaited()


def test_delete_requires_auth(
    record_client,
):
    client, db, _ = record_client

    app.dependency_overrides.pop(
        get_current_user
    )

    response = client.delete(RECORD_URL)

    assert response.status_code == 401

    service.crud.delete_owned_item.assert_not_awaited()

    db.commit.assert_not_awaited()