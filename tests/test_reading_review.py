from datetime import datetime
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest

from app.core.exceptions import AppException
from app.dependencies.auth import get_current_user
from app.main import app
from app.models.library_item import ReadingFormat, ReadingStatus
from app.services import library as library_service
from app.services import reading_review as service
from tests.test_library import (
    ITEM_ID, LIBRARY_URL, USER_ID,
    library_client, make_book, make_library_item,
)

REVIEW_URL = f"{LIBRARY_URL}/{ITEM_ID}/review"
NOW = datetime(2026, 12, 3, 5)


@pytest.fixture
def review_client(library_client, monkeypatch):
    client, db = library_client
    item = make_library_item(
        status=ReadingStatus.READING,
        current_page=120,
        started_at=NOW,
        reading_format=ReadingFormat.EBOOK,
    )
    item.rating = Decimal("3.0")
    item.review = "기존 감상평"
    book = make_book()
    monkeypatch.setattr(service.crud, "get_owned_item_for_update", AsyncMock(return_value=(item, book)))
    library_service.crud.get_owned_item.return_value = (item, book)
    library_service.crud.list_owned_items.return_value = ([(item, book)], 1)
    return client, db, item


@pytest.mark.parametrize("rating", [n / 2 for n in range(1, 11)])
def test_allowed_ratings(review_client, rating):
    client, db, item = review_client
    body = {"rating": rating, "review": "새 감상평"}
    r = client.put(REVIEW_URL, json=body)
    assert r.status_code == 200
    data = r.json()
    assert data["rating"] == rating and data["review"] == body["review"]
    assert item.rating == Decimal(str(rating))
    assert data["status"] == "READING" and data["reading_format"] == "EBOOK"
    assert data["current_page"] == 120 and data["progress_percent"] == 40.0
    assert item.started_at == NOW and item.finished_at is None
    service.crud.get_owned_item_for_update.assert_awaited_once_with(db=db, user_id=USER_ID, item_id=ITEM_ID)
    db.flush.assert_awaited_once()
    db.commit.assert_awaited_once()
    assert client.get(f"{LIBRARY_URL}/{ITEM_ID}").json()["rating"] == rating
    assert client.get(LIBRARY_URL).json()["items"][0]["review"] == body["review"]


@pytest.mark.parametrize("rating,review", [(None, "유지"), (4, None), (None, None), (5, ""), (4.5, "가" * 2000)])
def test_nullable_and_review_boundaries(review_client, rating, review):
    client, db, item = review_client
    r = client.put(REVIEW_URL, json={"rating": rating, "review": review})
    assert r.status_code == 200
    assert r.json()["rating"] == rating and r.json()["review"] == review
    assert item.review == review
    assert item.rating == (Decimal(str(rating)) if rating is not None else None)
    db.commit.assert_awaited_once()


@pytest.mark.parametrize("status", [ReadingStatus.WANT_TO_READ, ReadingStatus.COMPLETED])
def test_update_any_status(review_client, status):
    client, db, item = review_client
    item.status = status
    if status == ReadingStatus.WANT_TO_READ:
        item.current_page, item.started_at, item.finished_at = 0, None, None
    else:
        item.current_page, item.started_at, item.finished_at = 300, NOW, NOW
    before = (item.current_page, item.started_at, item.finished_at, item.reading_format)
    r = client.put(REVIEW_URL, json={"rating": 4.5, "review": "감상평"})
    assert r.status_code == 200 and r.json()["status"] == status.value
    assert (item.current_page, item.started_at, item.finished_at, item.reading_format) == before
    db.commit.assert_awaited_once()


@pytest.mark.parametrize("body", [
    {}, {"rating": 4.5}, {"review": "감상평"},
    *[{"rating": value, "review": None} for value in [0, -1, 5.5, 4.2, 4.50000001, "4.5", True, [], {}]],
    {"rating": 4.5, "review": "가" * 2001},
    {"rating": 4.5, "review": 123},
    {"rating": 4.5, "review": False},
    {"rating": 4.5, "review": None, "status": "COMPLETED"},
])
def test_invalid_input(review_client, body):
    client, db, _ = review_client
    r = client.put(REVIEW_URL, json=body)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "VALIDATION_ERROR"
    service.crud.get_owned_item_for_update.assert_not_awaited()
    db.commit.assert_not_awaited()


def test_same_review_no_update(review_client):
    client, db, _ = review_client
    r = client.put(REVIEW_URL, json={"rating": 3, "review": "기존 감상평"})
    assert r.status_code == 200
    db.flush.assert_not_awaited()
    db.commit.assert_awaited_once()


def test_metadata_failure_after_commit(review_client):
    client, db, item = review_client
    async def fail(**kwargs):
        db.commit.assert_awaited_once()
        raise AppException(status_code=503, code="UPSTREAM_UNAVAILABLE", message="테스트 장애")
    library_service.get_book_detail.side_effect = fail
    r = client.put(REVIEW_URL, json={"rating": 4.5, "review": "감상평"})
    assert r.status_code == 200
    data = r.json()
    assert data["metadata_status"] == "UNAVAILABLE" and data["book"] is None
    assert data["rating"] == 4.5 and item.review == "감상평"
    db.rollback.assert_not_awaited()


def test_not_owned(review_client):
    client, db, _ = review_client
    service.crud.get_owned_item_for_update.return_value = None
    assert client.put(REVIEW_URL, json={"rating": 4.5, "review": None}).status_code == 404
    db.commit.assert_not_awaited()
    db.rollback.assert_awaited_once()
    library_service.get_book_detail.assert_not_awaited()


def test_requires_auth(review_client):
    client, db, _ = review_client
    app.dependency_overrides.pop(get_current_user)
    assert client.put(REVIEW_URL, json={"rating": 4.5, "review": None}).status_code == 401
    service.crud.get_owned_item_for_update.assert_not_awaited()
    db.commit.assert_not_awaited()


@pytest.mark.parametrize("operation", ["flush", "commit"])
def test_database_failure_rolls_back(review_client, operation):
    client, db, _ = review_client
    getattr(db, operation).side_effect = RuntimeError("synthetic database failure")
    with pytest.raises(RuntimeError, match="synthetic database failure"):
        client.put(REVIEW_URL, json={"rating": 4.5, "review": "감상평"})
    db.rollback.assert_awaited_once()
    if operation == "flush":
        db.commit.assert_not_awaited()
    library_service.get_book_detail.assert_not_awaited()
