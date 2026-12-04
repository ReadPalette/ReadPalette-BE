from datetime import datetime
from unittest.mock import AsyncMock

import pytest

from app.dependencies.auth import get_current_user
from app.main import app
from app.models.library_item import ReadingStatus
from app.services import reading_period as service
from tests.test_reading_record import RECORD_URL, make_detail, record_client, service as record_service

URL = RECORD_URL + "/reading-period"


@pytest.fixture
def period_client(record_client, monkeypatch):
    client, db, _ = record_client
    item, _ = record_service.crud.get_owned_item_for_update.return_value

    async def metadata(**kwargs):
        db.commit.assert_awaited()
        return make_detail()

    lookup = AsyncMock(side_effect=metadata)
    monkeypatch.setattr(service, "get_owned_item_for_update", record_service.crud.get_owned_item_for_update)
    monkeypatch.setattr(service, "fetch_optional_metadata", lookup)
    monkeypatch.setattr(service, "utc_now", lambda: datetime(2026, 12, 4, 4))
    return client, db, item, lookup


@pytest.mark.parametrize("status,body,expected", [
    (ReadingStatus.READING, {"started_date": "2024-02-29"}, ("2024-02-28T15:00:00Z", None)),
    (ReadingStatus.READING, {"started_date": "2026-12-04"}, ("2026-12-03T15:00:00Z", None)),
    (ReadingStatus.COMPLETED, {"started_date": "2025-01-01"}, ("2024-12-31T15:00:00Z", "2026-12-02T05:00:00Z")),
    (ReadingStatus.COMPLETED, {"finished_date": "2026-12-04"}, ("2026-12-01T05:00:00Z", "2026-12-03T15:00:00Z")),
    (ReadingStatus.COMPLETED, {"finished_date": "2026-12-01"}, ("2026-12-01T05:00:00Z", "2026-12-01T05:00:00Z")),
    (ReadingStatus.COMPLETED, {"started_date": "2025-08-20", "finished_date": "2025-08-20"},
     ("2025-08-19T15:00:00Z", "2025-08-19T15:00:00Z")),
])
def test_date_update(period_client, status, body, expected):
    client, db, item, lookup = period_client
    item.status = status
    if status == ReadingStatus.COMPLETED:
        item.finished_at = datetime(2026, 12, 2, 5)
    result = client.patch(URL, json=body)
    assert result.status_code == 200
    data = result.json()
    assert (data["started_at"], data["finished_at"]) == expected
    assert (data["status"], data["current_page"], data["reading_format"], data["rating"], data["review"]) == (
        status, 120, "EBOOK", 4.5, "기존 독서 감상평",
    )
    db.flush.assert_awaited_once()
    db.commit.assert_awaited_once()
    lookup.assert_awaited_once()


def test_same_date_preserves_time_and_update_timestamp(period_client):
    client, db, item, lookup = period_client
    item.status = ReadingStatus.COMPLETED
    item.finished_at = datetime(2026, 12, 2, 5)
    for _ in range(2):
        result = client.patch(URL, json={"started_date": "2026-12-01", "finished_date": "2026-12-02"})
        assert result.status_code == 200
        assert result.json()["started_at"] == "2026-12-01T05:00:00Z"
        assert result.json()["finished_at"] == "2026-12-02T05:00:00Z"
        assert result.json()["updated_at"] == "2026-12-01T05:00:00Z"
    db.flush.assert_not_awaited()


@pytest.mark.parametrize("body", [
    {}, {"started_date": None}, {"finished_date": None}, {"started_at": "2026-01-01"},
    {"started_date": "2026-1-01"}, {"started_date": "2026-01-01T00:00:00Z"},
    {"started_date": "2026-02-29"}, {"started_date": 20260101}, {"started_date": True},
    {"started_date": "2026-01-01", "status": "READING"},
])
def test_invalid_body(period_client, body):
    client, db, _, lookup = period_client
    response = client.patch(URL, json=body)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    service.get_owned_item_for_update.assert_not_awaited()
    db.commit.assert_not_awaited()
    lookup.assert_not_awaited()


@pytest.mark.parametrize("status,body,code", [
    (ReadingStatus.WANT_TO_READ, {"started_date": "2026-12-01"}, 400),
    (ReadingStatus.READING, {"started_date": "2026-12-01", "finished_date": "2026-12-02"}, 400),
    (ReadingStatus.READING, {"started_date": "2026-12-05"}, 422),
    (ReadingStatus.READING, {"started_date": "1000-01-01"}, 422),
    (ReadingStatus.COMPLETED, {"finished_date": "2026-11-30"}, 422),
    (ReadingStatus.COMPLETED, {"started_date": "2026-12-03"}, 422),
    (ReadingStatus.COMPLETED, {"started_date": "2026-12-03", "finished_date": "2026-12-02"}, 422),
])
def test_invalid_state_or_period_rolls_back(period_client, status, body, code):
    client, db, item, lookup = period_client
    item.status = status
    item.finished_at = datetime(2026, 12, 2, 5) if status == ReadingStatus.COMPLETED else None
    original = item.started_at, item.finished_at
    assert client.patch(URL, json=body).status_code == code
    assert (item.started_at, item.finished_at) == original
    db.rollback.assert_awaited_once()
    db.flush.assert_not_awaited()
    lookup.assert_not_awaited()


def test_missing_or_foreign_and_unauthenticated(period_client):
    client, db, _, lookup = period_client
    service.get_owned_item_for_update.return_value = None
    assert client.patch(URL, json={"started_date": "2026-12-01"}).status_code == 404
    app.dependency_overrides.pop(get_current_user)
    response = client.patch(URL, json={"started_date": "2026-12-01"})
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert service.get_owned_item_for_update.await_count == 1
    db.commit.assert_not_awaited()
    lookup.assert_not_awaited()


def test_optional_metadata_failure_does_not_undo_edit(period_client):
    client, db, _, lookup = period_client
    lookup.side_effect = None
    lookup.return_value = None
    result = client.patch(URL, json={"started_date": "2025-01-01"})
    assert result.status_code == 200
    assert result.json()["metadata_status"] == "UNAVAILABLE"
    assert result.json()["book"] is None
    assert result.json()["started_at"] == "2024-12-31T15:00:00Z"
    db.commit.assert_awaited_once()
