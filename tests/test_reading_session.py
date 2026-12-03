from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError, OperationalError

from app.clients.yes24 import get_yes24_client
from app.core.database import get_db
from app.core.exceptions import AppException
from app.dependencies.auth import get_current_user
from app.main import app
from app.models.library_item import ReadingStatus
from app.schemas.book import BookDetail
from app.services import reading_session as service


USER_ID = 1
ITEM_ID = 10
PRODUCT_ID = 12345  # synthetic; no real YES24 call
REQUEST_ID = "df0a48b2-c2fb-46c7-8891-6d4149916efe"
URL = f"/api/v1/library/{ITEM_ID}/sessions"
NOW = datetime(2026, 12, 3, 15, 0)  # KST: 2026-12-04 00:00


def payload(pages=30):
    return {"request_id": REQUEST_ID, "pages_read": pages}


def existing_record(item_id=ITEM_ID, pages=30):
    return SimpleNamespace(
        id=15,
        library_item_id=item_id,
        user_id=USER_ID,
        request_id=REQUEST_ID,
        reading_date=date(2026, 12, 4),
        pages_read=pages,
        current_page_after=150,
        created_at=NOW,
    )


@pytest.fixture
def session_client(monkeypatch):
    db = AsyncMock()
    item = SimpleNamespace(
        id=ITEM_ID,
        user_id=USER_ID,
        book_id=1,
        status=ReadingStatus.READING,
        current_page=120,
        started_at=NOW,
        finished_at=None,
    )
    book = SimpleNamespace(id=1, yes24_item_id=PRODUCT_ID)
    detail = BookDetail(
        yes24_item_id=PRODUCT_ID,
        title="합성 테스트 도서",
        total_pages=300,
        product_url="https://www.yes24.com/product/goods/12345",
    )
    monkeypatch.setattr(service, "utc_now", lambda: NOW)
    monkeypatch.setattr(
        service.library_crud, "get_owned_item",
        AsyncMock(return_value=(item, book)),
    )
    monkeypatch.setattr(service.crud, "lock_owned_item", AsyncMock(return_value=item))
    monkeypatch.setattr(service.crud, "find_session", AsyncMock(return_value=None))

    async def metadata(**kwargs):
        # DB 읽기 트랜잭션 종료 후 네트워크 조회, 이후에 행 잠금.
        db.rollback.assert_awaited_once()
        service.crud.lock_owned_item.assert_not_awaited()
        return detail

    monkeypatch.setattr(service, "fetch_required_metadata", AsyncMock(side_effect=metadata))

    async def save(_db, **values):
        assert _db is db
        return SimpleNamespace(id=15, library_item_id=values["item_id"], **{
            key: value for key, value in values.items() if key != "item_id"
        })

    monkeypatch.setattr(service.crud, "create_session", AsyncMock(side_effect=save))
    old = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=USER_ID)
    app.dependency_overrides[get_yes24_client] = lambda: object()
    try:
        with TestClient(app) as client:
            yield client, db, item, detail
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(old)


def test_create_session_kst_and_increment(session_client):
    client, db, item, _ = session_client
    response = client.post(URL, json=payload())
    assert response.status_code == 201
    data = response.json()
    assert data == {
        "id": 15,
        "library_item_id": ITEM_ID,
        "request_id": REQUEST_ID,
        "reading_date": "2026-12-04",
        "pages_read": 30,
        "current_page_after": 150,
        "created_at": "2026-12-03T15:00:00Z",
    }
    assert item.current_page == 150
    assert item.status == ReadingStatus.READING
    assert item.finished_at is None
    service.crud.lock_owned_item.assert_awaited_once_with(db, USER_ID, ITEM_ID)
    service.crud.create_session.assert_awaited_once_with(
        db, user_id=USER_ID, item_id=ITEM_ID, request_id=REQUEST_ID,
        reading_date=date(2026, 12, 4), pages_read=30,
        current_page_after=150, created_at=NOW,
    )
    db.commit.assert_awaited_once()


def test_last_page_no_auto_completion(session_client):
    client, db, item, _ = session_client
    response = client.post(URL, json=payload(180))
    assert response.status_code == 201
    assert response.json()["current_page_after"] == 300
    assert item.status == ReadingStatus.READING
    assert item.finished_at is None
    db.commit.assert_awaited_once()


def test_unknown_total_pages(session_client):
    client, db, item, detail = session_client
    detail.total_pages = None
    response = client.post(URL, json=payload(500))
    assert response.status_code == 201
    assert item.current_page == 620
    db.commit.assert_awaited_once()


@pytest.mark.parametrize("current_page,total,pages", [(120, 300, 181), (2**32 - 1, None, 1)])
def test_exceeds_page_limit(session_client, current_page, total, pages):
    client, db, item, detail = session_client
    item.current_page = current_page
    detail.total_pages = total
    response = client.post(URL, json=payload(pages))
    assert response.status_code == 422
    assert item.current_page == current_page
    service.crud.create_session.assert_not_awaited()
    db.commit.assert_not_awaited()
    assert db.rollback.await_count == 2


@pytest.mark.parametrize("status", [ReadingStatus.WANT_TO_READ, ReadingStatus.COMPLETED])
def test_invalid_state(session_client, status):
    client, db, item, _ = session_client
    item.status = status
    assert client.post(URL, json=payload()).status_code == 400
    service.fetch_required_metadata.assert_not_awaited()
    service.crud.create_session.assert_not_awaited()
    db.commit.assert_not_awaited()


def test_replay_after_completion(session_client):
    client, db, item, _ = session_client
    item.status = ReadingStatus.COMPLETED
    item.current_page = 300
    service.crud.find_session.return_value = existing_record()
    response = client.post(URL, json=payload())
    assert response.status_code == 200
    assert response.json()["id"] == 15
    assert response.json()["current_page_after"] == 150  # original snapshot
    assert item.current_page == 300
    service.fetch_required_metadata.assert_not_awaited()
    service.crud.lock_owned_item.assert_not_awaited()
    service.crud.create_session.assert_not_awaited()
    db.commit.assert_awaited_once()


@pytest.mark.parametrize("item_id,pages", [(99, 30), (ITEM_ID, 31)])
def test_reused_uuid_conflict(session_client, item_id, pages):
    client, db, item, _ = session_client
    service.crud.find_session.return_value = existing_record(item_id, pages)
    response = client.post(URL, json=payload())
    assert response.status_code == 409
    assert item.current_page == 120
    service.fetch_required_metadata.assert_not_awaited()
    db.commit.assert_not_awaited()


def test_concurrent_replay_after_lock(session_client):
    client, db, item, _ = session_client
    service.crud.find_session.side_effect = [None, existing_record()]
    item.current_page = 150
    response = client.post(URL, json=payload())
    assert response.status_code == 200
    assert response.json()["current_page_after"] == 150
    assert item.current_page == 150
    service.crud.create_session.assert_not_awaited()
    db.commit.assert_awaited_once()


@pytest.mark.parametrize("item_id,expected_status", [(ITEM_ID, 200), (99, 409)])
def test_unique_collision_recheck(session_client, item_id, expected_status):
    client, db, _, _ = session_client
    service.crud.find_session.side_effect = [None, None, existing_record(item_id)]
    service.crud.create_session.side_effect = IntegrityError(
        "INSERT", {}, Exception(1062, "Duplicate entry for key 'uq_reading_sessions_user_request'"),
    )
    response = client.post(URL, json=payload())
    assert response.status_code == expected_status
    # AsyncMock does not simulate DB rollback state restoration.
    # Real rollback/atomicity is verified in the later MySQL integration test.
    assert db.rollback.await_count >= 2
    if expected_status == 200:
        db.commit.assert_awaited_once()
        assert response.json()["id"] == 15
    else:
        db.commit.assert_not_awaited()


def test_not_owned(session_client):
    client, db, _, _ = session_client
    service.library_crud.get_owned_item.return_value = None
    assert client.post(URL, json=payload()).status_code == 404
    service.crud.find_session.assert_not_awaited()
    service.fetch_required_metadata.assert_not_awaited()
    db.commit.assert_not_awaited()


def test_deleted_during_external_lookup(session_client):
    client, db, _, _ = session_client
    service.crud.lock_owned_item.return_value = None
    assert client.post(URL, json=payload()).status_code == 404
    service.crud.create_session.assert_not_awaited()
    db.commit.assert_not_awaited()


def test_state_changed_during_external_lookup(session_client):
    client, db, item, _ = session_client
    async def lock(*args):
        item.status = ReadingStatus.COMPLETED
        return item
    service.crud.lock_owned_item.side_effect = lock
    assert client.post(URL, json=payload()).status_code == 400
    service.crud.create_session.assert_not_awaited()
    db.commit.assert_not_awaited()


def test_upstream_failure(session_client):
    client, db, item, _ = session_client
    service.fetch_required_metadata.side_effect = AppException(
        status_code=503, code="UPSTREAM_UNAVAILABLE", message="외부 API 장애",
    )
    assert client.post(URL, json=payload()).status_code == 503
    assert item.current_page == 120
    service.crud.lock_owned_item.assert_not_awaited()
    db.commit.assert_not_awaited()


@pytest.mark.parametrize("errno", [1205, 1213])
def test_retryable_database_conflict(session_client, errno):
    client, db, _, _ = session_client
    service.crud.create_session.side_effect = OperationalError(
        "INSERT", {}, Exception(errno, "lock conflict"),
    )
    response = client.post(URL, json=payload())
    assert response.status_code == 503
    assert response.headers["Retry-After"] == "1"
    assert db.rollback.await_count >= 2
    db.commit.assert_not_awaited()


@pytest.mark.parametrize("body", [
    {},
    {"request_id": "not-uuid", "pages_read": 30},
    {"request_id": REQUEST_ID},
    payload(0), payload(-1), payload(2001), payload(1.5), payload("30"), payload(True), payload(None),
    {**payload(), "reading_date": "2026-12-01"},
])
def test_invalid_input(session_client, body):
    client, db, _, _ = session_client
    assert client.post(URL, json=body).status_code == 422
    service.library_crud.get_owned_item.assert_not_awaited()
    db.commit.assert_not_awaited()


def test_uuid_normalization(session_client):
    client, _, _, _ = session_client
    response = client.post(URL, json={"request_id": REQUEST_ID.upper(), "pages_read": 30})
    assert response.status_code == 201
    assert response.json()["request_id"] == REQUEST_ID


def test_requires_auth(session_client):
    client, db, _, _ = session_client
    app.dependency_overrides.pop(get_current_user)
    assert client.post(URL, json=payload()).status_code == 401
    service.library_crud.get_owned_item.assert_not_awaited()
    db.commit.assert_not_awaited()
