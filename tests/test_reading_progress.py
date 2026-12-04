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
from app.services import reading_progress as service


USER_ID = 1
ITEM_ID = 10
PRODUCT_ID = 12345

PROGRESS_URL = (
    f"/api/v1/library/{ITEM_ID}/progress"
)

STARTED_AT = datetime(2026, 12, 1, 5, 0)


@pytest.fixture
def progress_client(monkeypatch):

    db = AsyncMock()

    book = SimpleNamespace(
        id=1,
        yes24_item_id=PRODUCT_ID,
    )

    item = SimpleNamespace(
        id=ITEM_ID,
        user_id=USER_ID,
        book_id=1,
        status=ReadingStatus.READING,
        reading_format="EBOOK",
        tags=[],
        current_page=120,
        rating=Decimal("4.5"),
        review="기존 감상평",
        started_at=STARTED_AT,
        finished_at=None,
        created_at=STARTED_AT,
        updated_at=STARTED_AT,
    )

    detail = BookDetail(
        yes24_item_id=PRODUCT_ID,
        title="테스트 도서",
        total_pages=300,
        product_url=(
            "https://www.yes24.com/product/goods/"
            f"{PRODUCT_ID}"
        ),
    )

    monkeypatch.setattr(
        service.crud,
        "get_owned_item_for_update",
        AsyncMock(return_value=(item, book)),
    )

    monkeypatch.setattr(
        service,
        "fetch_required_metadata",
        AsyncMock(return_value=detail),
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
            yield client, db, item, detail

    finally:
        app.dependency_overrides.clear()

        app.dependency_overrides.update(
            previous_overrides,
        )


@pytest.mark.parametrize(
    "current_page,expected_progress",
    [
        (0, 0.0),
        (1, 0.3),
        (60, 20.0),
        (150, 50.0),
        (300, 100.0),
    ],
)
def test_update_progress(
    progress_client,
    current_page,
    expected_progress,
):
    client, db, item, _ = progress_client

    response = client.patch(
        PROGRESS_URL,
        json={
            "current_page": current_page,
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["current_page"] == current_page

    assert data["progress_percent"] == (
        expected_progress
    )

    # 100%에서도 자동 완독하지 않음
    assert data["status"] == "READING"
    assert data["reading_format"] == "EBOOK"
    assert data["finished_at"] is None

    # 기존 별점 및 감상평 유지
    assert data["rating"] == 4.5
    assert data["review"] == "기존 감상평"

    assert item.started_at == STARTED_AT

    db.flush.assert_awaited_once()
    db.commit.assert_awaited_once()

    assert service.crud.get_owned_item_for_update.await_args_list == [
        call(db=db, user_id=USER_ID, item_id=ITEM_ID),
        call(db=db, user_id=USER_ID, item_id=ITEM_ID),
    ]



def test_progress_exceeds_total_pages(
    progress_client,
):
    client, db, item, _ = progress_client

    response = client.patch(
        PROGRESS_URL,
        json={
            "current_page": 301,
        },
    )

    assert response.status_code == 422

    assert item.current_page == 120

    assert db.rollback.await_count == 2
    db.commit.assert_not_awaited()


def test_progress_without_total_pages(
    progress_client,
):
    client, db, _, detail = progress_client

    detail.total_pages = None

    response = client.patch(
        PROGRESS_URL,
        json={
            "current_page": 500,
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["current_page"] == 500
    assert data["total_pages"] is None
    assert data["progress_percent"] is None

    db.commit.assert_awaited_once()


def test_same_progress(
    progress_client,
):
    client, db, _, _ = progress_client

    response = client.patch(
        PROGRESS_URL,
        json={
            "current_page": 120,
        },
    )

    assert response.status_code == 200

    assert response.json()["progress_percent"] == 40.0

    db.flush.assert_not_awaited()
    db.commit.assert_awaited_once()


@pytest.mark.parametrize(
    "status",
    [
        ReadingStatus.WANT_TO_READ,
        ReadingStatus.COMPLETED,
    ],
)
def test_invalid_reading_status(
    progress_client,
    status,
):
    client, db, item, _ = progress_client

    item.status = status

    response = client.patch(
        PROGRESS_URL,
        json={
            "current_page": 100,
        },
    )

    assert response.status_code == 400

    service.fetch_required_metadata.assert_not_awaited()

    db.rollback.assert_awaited_once()
    db.commit.assert_not_awaited()


def test_progress_not_owned(
    progress_client,
):
    client, db, _, _ = progress_client

    service.crud.get_owned_item_for_update.return_value = (
        None
    )

    response = client.patch(
        PROGRESS_URL,
        json={
            "current_page": 150,
        },
    )

    assert response.status_code == 404

    service.fetch_required_metadata.assert_not_awaited()

    db.commit.assert_not_awaited()


def test_progress_upstream_failure(
    progress_client,
):
    client, db, item, _ = progress_client

    service.fetch_required_metadata.side_effect = (
        AppException(
            status_code=503,
            code="UPSTREAM_UNAVAILABLE",
            message="외부 API 연결 실패",
        )
    )

    response = client.patch(
        PROGRESS_URL,
        json={
            "current_page": 150,
        },
    )

    assert response.status_code == 503

    assert item.current_page == 120

    assert db.rollback.await_count == 2
    db.commit.assert_not_awaited()


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"current_page": -1},
        {"current_page": 1.5},
        {"current_page": "100"},
        {"current_page": True},
        {"current_page": None},
        {"current_page": 2**32},
        {
            "current_page": 100,
            "status": "COMPLETED",
        },
    ],
)
def test_invalid_progress_input(
    progress_client,
    body,
):
    client, db, _, _ = progress_client

    response = client.patch(
        PROGRESS_URL,
        json=body,
    )

    assert response.status_code == 422

    service.crud.get_owned_item_for_update.assert_not_awaited()

    db.commit.assert_not_awaited()


def test_progress_requires_auth(
    progress_client,
):
    client, db, _, _ = progress_client

    app.dependency_overrides.pop(
        get_current_user
    )

    response = client.patch(
        PROGRESS_URL,
        json={
            "current_page": 100,
        },
    )

    assert response.status_code == 401

    service.crud.get_owned_item_for_update.assert_not_awaited()

    db.commit.assert_not_awaited()
    db.commit.assert_not_awaited()