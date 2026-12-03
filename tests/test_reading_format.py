from datetime import datetime
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest

from app.core.exceptions import AppException
from app.dependencies.auth import get_current_user
from app.main import app
from app.models.library_item import ReadingFormat, ReadingStatus
from app.services import library as library_service
from app.services import reading_format as service
from tests.test_library import (
    ITEM_ID, LIBRARY_URL, PRODUCT_ID, USER_ID,
    library_client, make_book, make_library_item,
)

FORMAT_URL = f"{LIBRARY_URL}/{ITEM_ID}/format"
NOW = datetime(2026, 12, 3, 5)


@pytest.mark.parametrize("value", ["PAPER", "EBOOK", "AUDIOBOOK", None])
def test_register_format(library_client, value):
    client, db = library_client
    r = client.post(LIBRARY_URL, json={"yes24_item_id": PRODUCT_ID, "reading_format": value})
    assert r.status_code == 201
    assert r.json()["reading_format"] == value
    assert library_service.crud.create_library_item.await_args.kwargs["reading_format"] == value
    db.commit.assert_awaited_once()


@pytest.mark.parametrize("value", ["ebook", "INVALID", 1, True, [], {}])
def test_register_invalid_format(library_client, value):
    client, db = library_client
    r = client.post(LIBRARY_URL, json={"yes24_item_id": PRODUCT_ID, "reading_format": value})
    assert r.status_code == 422
    library_service.crud.create_library_item.assert_not_awaited()
    db.commit.assert_not_awaited()


@pytest.fixture
def format_client(library_client, monkeypatch):
    client, db = library_client
    item = make_library_item(
        status=ReadingStatus.READING,
        current_page=120,
        started_at=NOW,
        reading_format=ReadingFormat.PAPER,
    )
    item.rating = Decimal("4.5")
    item.review = "기존 감상평"
    book = make_book()
    monkeypatch.setattr(service.crud, "get_owned_item_for_update", AsyncMock(return_value=(item, book)))
    library_service.crud.get_owned_item.return_value = (item, book)
    library_service.crud.list_owned_items.return_value = ([(item, book)], 1)
    return client, db, item


@pytest.mark.parametrize("value", ["EBOOK", "AUDIOBOOK", None])
def test_update_format(format_client, value):
    client, db, item = format_client
    r = client.patch(FORMAT_URL, json={"reading_format": value})
    assert r.status_code == 200
    data = r.json()
    assert data["reading_format"] == value
    assert item.reading_format == value
    assert data["status"] == "READING"
    assert data["current_page"] == 120 and data["progress_percent"] == 40.0
    assert data["rating"] == 4.5 and data["review"] == "기존 감상평"
    assert item.started_at == NOW and item.finished_at is None
    service.crud.get_owned_item_for_update.assert_awaited_once_with(db=db, user_id=USER_ID, item_id=ITEM_ID)
    db.flush.assert_awaited_once()
    db.commit.assert_awaited_once()
    assert client.get(f"{LIBRARY_URL}/{ITEM_ID}").json()["reading_format"] == value
    assert client.get(LIBRARY_URL).json()["items"][0]["reading_format"] == value


@pytest.mark.parametrize("status", [ReadingStatus.WANT_TO_READ, ReadingStatus.COMPLETED])
def test_update_any_status(format_client, status):
    client, db, item = format_client
    item.status = status
    if status == ReadingStatus.WANT_TO_READ:
        item.current_page, item.started_at, item.finished_at = 0, None, None
    else:
        item.current_page, item.started_at, item.finished_at = 300, NOW, NOW
    before = (item.current_page, item.started_at, item.finished_at)
    r = client.patch(FORMAT_URL, json={"reading_format": "EBOOK"})
    assert r.status_code == 200 and r.json()["status"] == status.value
    assert (item.current_page, item.started_at, item.finished_at) == before
    db.commit.assert_awaited_once()


def test_same_format_no_update(format_client):
    client, db, _ = format_client
    r = client.patch(FORMAT_URL, json={"reading_format": "PAPER"})
    assert r.status_code == 200
    db.flush.assert_not_awaited()
    db.commit.assert_awaited_once()


def test_metadata_failure_after_commit(format_client):
    client, db, item = format_client
    async def fail(**kwargs):
        db.commit.assert_awaited_once()
        raise AppException(status_code=503, code="UPSTREAM_UNAVAILABLE", message="테스트 장애")
    library_service.get_book_detail.side_effect = fail
    r = client.patch(FORMAT_URL, json={"reading_format": "EBOOK"})
    assert r.status_code == 200
    data = r.json()
    assert data["metadata_status"] == "UNAVAILABLE" and data["book"] is None
    assert data["reading_format"] == "EBOOK" and item.reading_format == "EBOOK"
    db.rollback.assert_not_awaited()


def test_not_owned(format_client):
    client, db, _ = format_client
    service.crud.get_owned_item_for_update.return_value = None
    assert client.patch(FORMAT_URL, json={"reading_format": "EBOOK"}).status_code == 404
    db.commit.assert_not_awaited()
    db.rollback.assert_awaited_once()
    library_service.get_book_detail.assert_not_awaited()


@pytest.mark.parametrize("body", [{}, {"reading_format": "UNKNOWN"}, {"reading_format": "ebook"}, {"reading_format": 0}, {"reading_format": True}, {"reading_format": "PAPER", "status": "COMPLETED"}])
def test_invalid_update(format_client, body):
    client, db, _ = format_client
    assert client.patch(FORMAT_URL, json=body).status_code == 422
    service.crud.get_owned_item_for_update.assert_not_awaited()
    db.commit.assert_not_awaited()


def test_requires_auth(format_client):
    client, db, _ = format_client
    app.dependency_overrides.pop(get_current_user)
    assert client.patch(FORMAT_URL, json={"reading_format": "EBOOK"}).status_code == 401
    db.commit.assert_not_awaited()
    service.crud.get_owned_item_for_update.assert_not_awaited()


def test_database_failure_rolls_back(format_client):
    client, db, _ = format_client
    db.flush.side_effect = RuntimeError("synthetic database failure")
    # TestClient raises unhandled server exceptions by default.
    with pytest.raises(RuntimeError, match="synthetic database failure"):
        client.patch(FORMAT_URL, json={"reading_format": "EBOOK"})
    db.rollback.assert_awaited_once()
    db.commit.assert_not_awaited()
    library_service.get_book_detail.assert_not_awaited()
