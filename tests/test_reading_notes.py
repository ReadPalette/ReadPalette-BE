from datetime import datetime, timezone
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.clients.yes24 import Yes24Client, get_yes24_client
from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import create_access_token
from app.main import app
from app.models import Base, Book, LibraryItem, User

URL = "/api/v1/library/1/notes"


@pytest.fixture
def notes_client(monkeypatch):
    monkeypatch.setenv("MYSQL_DATABASE", "test_db")
    monkeypatch.setenv("MYSQL_USER", "test_user")
    monkeypatch.setenv("MYSQL_PASSWORD", "test_password")
    monkeypatch.setenv("JWT_SECRET_KEY", "reading-notes-test-secret-key-only")
    get_settings.cache_clear()
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine, tables=[User.__table__, Book.__table__, LibraryItem.__table__])
    with engine.begin() as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys = ON")
        connection.execute(text(
            "CREATE TABLE reading_notes (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "library_item_id INTEGER NOT NULL, user_id INTEGER NOT NULL, text TEXT NOT NULL, "
            "page INTEGER CHECK(page >= 1), created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL, "
            "FOREIGN KEY(library_item_id,user_id) REFERENCES library_items(id,user_id) ON DELETE CASCADE)"
        ))
        connection.execute(text(
            "INSERT INTO users VALUES "
            "(1,'one@example.test','synthetic','one',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP),"
            "(2,'two@example.test','synthetic','two',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)"
        ))
        connection.execute(text(
            "INSERT INTO books (id,yes24_item_id,created_at) VALUES "
            "(1,101,CURRENT_TIMESTAMP),(2,102,CURRENT_TIMESTAMP)"
        ))
        connection.execute(text(
            "INSERT INTO library_items (id,user_id,book_id,status,current_page,started_at,finished_at,created_at,updated_at) VALUES "
            "(1,1,1,'WANT_TO_READ',0,NULL,NULL,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP),"
            "(2,1,2,'READING',12,CURRENT_TIMESTAMP,NULL,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP),"
            "(3,2,1,'COMPLETED',100,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)"
        ))

    upstream = AsyncMock()
    sessions = []

    async def override_db():
        with Session(engine, autoflush=False, expire_on_commit=False) as session:
            db = AsyncMock(wraps=session)
            db.add = session.add
            sessions.append(session)
            try:
                yield db
            except Exception:
                session.rollback()
                raise
            finally:
                sessions.pop()

    async def handle(request):
        assert all(not session.in_transaction() for session in sessions)
        return await upstream(request)

    async def mock_yes24():
        async with httpx.AsyncClient(
            base_url="https://example.test", headers={"X-Api-Key": "synthetic-only"},
            transport=httpx.MockTransport(handle),
        ) as client:
            yield Yes24Client(client)

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_yes24_client] = mock_yes24
    try:
        with TestClient(app) as client:
            yield client, engine, upstream
    finally:
        app.dependency_overrides.pop(get_db)
        app.dependency_overrides.pop(get_yes24_client)
        get_settings.cache_clear()
        engine.dispose()


def headers(user_id=1):
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def detail(pages):
    return httpx.Response(200, json={"success": True, "data": {"items": [{
        "itemId": 101, "title": "합성 도서", "pages": pages,
    }]}})


def test_create_list_update_delete_without_yes24(notes_client):
    client, _, upstream = notes_client
    assert client.get(URL, headers=headers()).json() == {
        "items": [], "page": 1, "page_size": 20, "total_count": 0, "total_pages": 0,
    }
    response = client.post(URL, headers=headers(), json={"text": " \n 기억할 문장 \t"})
    assert response.status_code == 201
    original = response.json()
    assert original["text"] == "기억할 문장" and original["page"] is None
    assert original["created_at"].endswith("Z") and original["updated_at"].endswith("Z")
    assert set(original) == {"id", "library_item_id", "text", "page", "created_at", "updated_at"}
    path = f'{URL}/{original["id"]}'
    assert client.patch(path, headers=headers(), json={"text": " 기억할 문장 "}).json() == original
    updated = client.patch(path, headers=headers(), json={"text": "수정"}).json()
    assert updated["text"] == "수정" and updated["page"] is None
    assert updated["created_at"] == original["created_at"]
    assert datetime.fromisoformat(updated["updated_at"]).tzinfo == timezone.utc
    assert client.get(URL, headers=headers()).json()["items"] == [updated]
    response = client.delete(path, headers=headers())
    assert response.status_code == 204 and response.content == b""
    assert client.delete(path, headers=headers()).status_code == 404
    upstream.assert_not_awaited()


def test_pagination_and_equal_created_at_order(notes_client):
    client, engine, upstream = notes_client
    ids = [
        client.post(URL, headers=headers(), json={"text": word, "page": None}).json()["id"]
        for word in ["첫째", "둘째", "셋째"]
    ]
    with engine.begin() as connection:
        connection.execute(text("UPDATE reading_notes SET created_at='2026-12-04 00:00:00'"))
    first = client.get(URL, params={"page_size": 2}, headers=headers()).json()
    assert [item["id"] for item in first["items"]] == ids[::-1][:2]
    assert first["total_count"] == 3 and first["total_pages"] == 2
    second = client.get(URL, params={"page": 2, "page_size": 2}, headers=headers()).json()
    assert [item["id"] for item in second["items"]] == ids[:1]
    assert client.get(URL, params={"page": 3, "page_size": 2}, headers=headers()).json()["items"] == []
    upstream.assert_not_awaited()


@pytest.mark.parametrize("value", ["", " \n\t", None, 123, False, ["메모"], "가" * 1001])
def test_invalid_text(notes_client, value):
    client, _, upstream = notes_client
    assert client.post(URL, headers=headers(), json={"text": value}).status_code == 422
    note = client.post(URL, headers=headers(), json={"text": "가"}).json()
    assert client.patch(f'{URL}/{note["id"]}', headers=headers(), json={"text": value}).status_code == 422
    upstream.assert_not_awaited()


@pytest.mark.parametrize("page", [0, -1, "1", 1.0, True, 2**32])
def test_invalid_page(notes_client, page):
    client, _, upstream = notes_client
    assert client.post(URL, headers=headers(), json={"text": "메모", "page": page}).status_code == 422
    note = client.post(URL, headers=headers(), json={"text": "메모"}).json()
    assert client.patch(f'{URL}/{note["id"]}', headers=headers(), json={"page": page}).status_code == 422
    upstream.assert_not_awaited()


def test_page_validation_and_patch_preserves_fields(notes_client):
    client, _, upstream = notes_client
    upstream.side_effect = [detail(120), detail(120), detail(119), detail(None)]
    body = {"text": " " + "가" * 1000 + " ", "page": 120}
    note = client.post(URL, headers=headers(), json=body).json()
    assert note["text"] == "가" * 1000 and note["page"] == 120
    path = f'{URL}/{note["id"]}'
    assert client.patch(path, headers=headers(), json={"page": 120}).json() == note
    assert client.patch(path, headers=headers(), json={"text": "변경"}).json()["page"] == 120
    assert upstream.await_count == 1
    assert client.post(URL, headers=headers(), json={"text": "메모", "page": 121}).status_code == 422
    assert client.patch(path, headers=headers(), json={"page": 121}).status_code == 422
    updated = client.patch(path, headers=headers(), json={"page": 2**32 - 1}).json()
    assert updated["page"] == 2**32 - 1 and updated["text"] == "변경"
    assert client.patch(path, headers=headers(), json={"page": None}).json()["page"] is None
    assert upstream.await_count == 4


def test_required_metadata_failure_rolls_back(notes_client):
    client, _, upstream = notes_client
    note = client.post(URL, headers=headers(), json={"text": "기존 메모"}).json()
    upstream.side_effect = [httpx.Response(503), httpx.Response(502, text="synthetic failure")]
    response = client.patch(f'{URL}/{note["id"]}', headers=headers(), json={"page": 1, "text": "변경"})
    assert response.status_code == 503 and response.json()["error"]["code"] == "UPSTREAM_UNAVAILABLE"
    assert client.post(URL, headers=headers(), json={"text": "실패", "page": 1}).status_code == 503
    assert client.get(URL, headers=headers()).json()["items"] == [note]


@pytest.mark.parametrize("body", [{}, {"unknown": 3}])
def test_invalid_patch_shape(notes_client, body):
    client, _, upstream = notes_client
    note = client.post(URL, headers=headers(), json={"text": "메모"}).json()
    assert client.patch(f'{URL}/{note["id"]}', headers=headers(), json=body).status_code == 422
    upstream.assert_not_awaited()


def test_ownership_url_scope_and_cascade(notes_client):
    client, engine, upstream = notes_client
    note = client.post(URL, headers=headers(), json={"text": "내 메모"}).json()
    path = f'{URL}/{note["id"]}'
    other = headers(2)
    assert client.get(URL, headers=other).status_code == 404
    assert client.get("/api/v1/library/999/notes", headers=headers()).status_code == 404
    assert client.post(URL, headers=other, json={"text": "메모", "page": 1}).status_code == 404
    for wrong_path, auth in [(path, other), (f'/api/v1/library/2/notes/{note["id"]}', headers())]:
        assert client.patch(wrong_path, headers=auth, json={"page": 1}).status_code == 404
        assert client.delete(wrong_path, headers=auth).status_code == 404
    assert client.post("/api/v1/library/2/notes", headers=headers(), json={"text": "읽는 중"}).status_code == 201
    assert client.post("/api/v1/library/3/notes", headers=other, json={"text": "완독"}).status_code == 201
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM library_items WHERE id=1"))
        assert connection.scalar(text("SELECT COUNT(*) FROM reading_notes")) == 2
    assert client.get(URL, headers=headers()).status_code == 404
    upstream.assert_not_awaited()


@pytest.mark.parametrize("authorization", [{}, {"Authorization": "Bearer invalid"}])
def test_all_methods_require_jwt(notes_client, authorization):
    client, _, upstream = notes_client
    for method, path, kwargs in [
        ("GET", URL, {}), ("POST", URL, {"json": {"text": "메모"}}),
        ("PATCH", f"{URL}/1", {"json": {"text": "메모"}}), ("DELETE", f"{URL}/1", {}),
    ]:
        response = client.request(method, path, headers=authorization, **kwargs)
        assert response.status_code == 401 and response.headers["WWW-Authenticate"] == "Bearer"
    upstream.assert_not_awaited()
