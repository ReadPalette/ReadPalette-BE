from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.exc import IntegrityError, OperationalError

from app.core.exceptions import AppException
from app.dependencies.auth import get_current_user
from app.main import app
from app.models.library_item import ReadingFormat, ReadingStatus
from app.services import library as library_service
from app.services import tag as service
from tests.test_library import ITEM_ID, LIBRARY_URL, USER_ID, library_client, make_book, make_library_item

TAGS_URL = "/api/v1/tags"
ITEM_TAGS_URL = f"{LIBRARY_URL}/{ITEM_ID}/tags"
NOW = datetime(2026, 12, 3, 5)


def tag(id=1, name="SF"):
    return SimpleNamespace(id=id, user_id=USER_ID, name=name, created_at=NOW)


@pytest.fixture
def tag_client(library_client, monkeypatch):
    client, db = library_client
    item = make_library_item(status=ReadingStatus.READING, current_page=120, started_at=NOW, reading_format=ReadingFormat.EBOOK)
    item.tags = [tag(1, "SF")]
    item.rating = 4.5
    item.review = "기존 감상평"
    book = make_book()
    owned = {1: item.tags[0], 2: tag(2, "소설")}
    monkeypatch.setattr(service.crud, "list_tags", AsyncMock(return_value=list(owned.values())))
    monkeypatch.setattr(service.crud, "create_tag", AsyncMock(side_effect=lambda **kw: tag(3, kw["name"])))
    monkeypatch.setattr(service.crud, "delete_tag", AsyncMock(return_value=True))
    monkeypatch.setattr(service.crud, "get_owned_tag", AsyncMock(side_effect=lambda **kw: owned.get(kw["tag_id"])))
    monkeypatch.setattr(service.crud, "lock_owned_tags", AsyncMock(side_effect=lambda **kw: [t for i, t in owned.items() if i in kw["tag_ids"]]))
    # Simulate association replacement in the next read without altering the
    # view-only snapshot of the original item used by the mutation response.
    async def replace(**kw):
        new_item = SimpleNamespace(**vars(item))
        new_item.tags = [t for i, t in owned.items() if i in kw["tag_ids"]]
        library_service.crud.get_owned_item.return_value = (new_item, book)
        library_service.crud.list_owned_items.return_value = ([(new_item, book)], 1)
    monkeypatch.setattr(service.crud, "replace_item_tags", AsyncMock(side_effect=replace))
    monkeypatch.setattr(service.record_crud, "get_owned_item_for_update", AsyncMock(return_value=(item, book)))
    library_service.crud.get_owned_item.return_value = (item, book)
    library_service.crud.list_owned_items.return_value = ([(item, book)], 1)
    return client, db, item


def test_list_tags(tag_client):
    client, db, _ = tag_client
    r = client.get(TAGS_URL)
    assert r.status_code == 200
    assert [t["id"] for t in r.json()["items"]] == [1, 2]
    assert r.json()["items"][0]["created_at"].endswith("Z")
    service.crud.list_tags.assert_awaited_once_with(db=db, user_id=USER_ID)


def test_empty_tags(tag_client):
    client, _, _ = tag_client
    service.crud.list_tags.return_value = []
    assert client.get(TAGS_URL).json() == {"items": []}


@pytest.mark.parametrize("name,expected", [("  SF  ", "SF"), ("가" * 50, "가" * 50)])
def test_create_tag(tag_client, name, expected):
    client, db, _ = tag_client
    r = client.post(TAGS_URL, json={"name": name})
    assert r.status_code == 201 and r.json()["name"] == expected
    service.crud.create_tag.assert_awaited_once_with(db=db, user_id=USER_ID, name=expected)
    db.commit.assert_awaited_once()


@pytest.mark.parametrize("body", [{}, {"name": "  "}, {"name": "가" * 51}, {"name": None}, {"name": 1}, {"name": True}, {"name": "SF", "user_id": 2}])
def test_invalid_tag_name(tag_client, body):
    client, db, _ = tag_client
    assert client.post(TAGS_URL, json=body).status_code == 422
    service.crud.create_tag.assert_not_awaited()
    db.commit.assert_not_awaited()


def test_duplicate_tag(tag_client):
    client, db, _ = tag_client
    service.crud.create_tag.side_effect = IntegrityError(None, None, Exception(1062, "Duplicate entry for key 'uq_tags_user_name'"))
    r = client.post(TAGS_URL, json={"name": "sf"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "TAG_ALREADY_EXISTS"
    db.rollback.assert_awaited_once()
    db.commit.assert_not_awaited()


def test_delete_tag(tag_client):
    client, db, _ = tag_client
    r = client.delete(TAGS_URL + "/1")
    assert r.status_code == 204 and not r.content
    service.crud.delete_tag.assert_awaited_once_with(db=db, user_id=USER_ID, tag_id=1)
    db.commit.assert_awaited_once()


def test_delete_not_owned(tag_client):
    client, db, _ = tag_client
    service.crud.delete_tag.return_value = False
    assert client.delete(TAGS_URL + "/999").status_code == 404
    db.rollback.assert_awaited_once()
    db.commit.assert_not_awaited()


@pytest.mark.parametrize("ids", [[2, 1], [2], []])
def test_replace_tags(tag_client, ids):
    client, db, item = tag_client
    r = client.put(ITEM_TAGS_URL, json={"tag_ids": ids})
    assert r.status_code == 200
    data = r.json()
    assert [t["id"] for t in data["tags"]] == sorted(ids)
    assert data["status"] == "READING" and data["current_page"] == 120
    assert data["rating"] == 4.5 and data["review"] == "기존 감상평" and data["reading_format"] == "EBOOK"
    service.record_crud.get_owned_item_for_update.assert_awaited_once_with(db=db, user_id=USER_ID, item_id=ITEM_ID)
    service.crud.lock_owned_tags.assert_awaited_once_with(db=db, user_id=USER_ID, tag_ids=ids)
    service.crud.replace_item_tags.assert_awaited_once_with(db=db, user_id=USER_ID, item_id=ITEM_ID, tag_ids=ids)
    db.commit.assert_awaited_once()
    assert [t["id"] for t in client.get(f"{LIBRARY_URL}/{ITEM_ID}").json()["tags"]] == sorted(ids)
    assert [t["id"] for t in client.get(LIBRARY_URL).json()["items"][0]["tags"]] == sorted(ids)


@pytest.mark.parametrize("body", [{}, {"tag_ids": None}, {"tag_ids": [1, 1]}, {"tag_ids": [0]}, {"tag_ids": [-1]}, {"tag_ids": [True]}, {"tag_ids": [1.0]}, {"tag_ids": ["1"]}, {"tag_ids": [2**53]}, {"tag_ids": list(range(1,22))}, {"tag_ids": [], "user_id": 2}])
def test_invalid_tag_ids(tag_client, body):
    client, db, _ = tag_client
    assert client.put(ITEM_TAGS_URL, json=body).status_code == 422
    service.record_crud.get_owned_item_for_update.assert_not_awaited()
    service.crud.replace_item_tags.assert_not_awaited()
    db.commit.assert_not_awaited()


def test_replace_unowned_tag_is_atomic(tag_client):
    client, db, item = tag_client
    assert client.put(ITEM_TAGS_URL, json={"tag_ids": [2, 999]}).status_code == 404
    service.crud.replace_item_tags.assert_not_awaited()
    assert [t.id for t in item.tags] == [1]
    db.rollback.assert_awaited_once()
    db.commit.assert_not_awaited()


def test_replace_unowned_library(tag_client):
    client, db, _ = tag_client
    service.record_crud.get_owned_item_for_update.return_value = None
    assert client.put(ITEM_TAGS_URL, json={"tag_ids": [1]}).status_code == 404
    service.crud.lock_owned_tags.assert_not_awaited()
    service.crud.replace_item_tags.assert_not_awaited()
    db.rollback.assert_awaited_once()


def test_library_filter(tag_client):
    client, db, _ = tag_client
    r = client.get(LIBRARY_URL, params={"tag_id": 1, "status": "READING", "page": 2, "page_size": 5})
    assert r.status_code == 200
    service.crud.get_owned_tag.assert_awaited_once_with(db=db, user_id=USER_ID, tag_id=1)
    library_service.crud.list_owned_items.assert_awaited_once_with(db=db, user_id=USER_ID, status=ReadingStatus.READING, page=2, page_size=5, sort="updated_desc", tag_id=1)


def test_filter_unowned_tag(tag_client):
    client, _, _ = tag_client
    assert client.get(LIBRARY_URL, params={"tag_id": 999}).status_code == 404
    library_service.crud.list_owned_items.assert_not_awaited()


def test_metadata_failure_after_commit(tag_client):
    client, db, _ = tag_client
    async def fail(**kw):
        db.commit.assert_awaited_once()
        raise AppException(status_code=503, code="UPSTREAM_UNAVAILABLE", message="테스트 장애")
    library_service.get_book_detail.side_effect = fail
    r = client.put(ITEM_TAGS_URL, json={"tag_ids": [2]})
    assert r.status_code == 200 and r.json()["book"] is None
    assert r.json()["metadata_status"] == "UNAVAILABLE" and r.json()["tags"][0]["id"] == 2
    db.rollback.assert_not_awaited()


@pytest.mark.parametrize("errno", [1205, 1213])
def test_lock_conflict(tag_client, errno):
    client, db, _ = tag_client
    service.crud.replace_item_tags.side_effect = OperationalError(None, None, Exception(errno, "lock conflict"))
    r = client.put(ITEM_TAGS_URL, json={"tag_ids": [1]})
    assert r.status_code == 503 and r.headers["Retry-After"] == "1"
    db.rollback.assert_awaited_once()
    db.commit.assert_not_awaited()


def test_database_failure_rolls_back(tag_client):
    client, db, _ = tag_client
    service.crud.replace_item_tags.side_effect = RuntimeError("synthetic failure")
    with pytest.raises(RuntimeError, match="synthetic failure"):
        client.put(ITEM_TAGS_URL, json={"tag_ids": [2]})
    db.rollback.assert_awaited_once()
    db.commit.assert_not_awaited()


@pytest.mark.parametrize("method,path,body", [("GET", TAGS_URL, None), ("POST", TAGS_URL, {"name": "SF"}), ("DELETE", TAGS_URL + "/1", None), ("PUT", ITEM_TAGS_URL, {"tag_ids": [1]})])
def test_requires_auth(tag_client, method, path, body):
    client, db, _ = tag_client
    app.dependency_overrides.pop(get_current_user)
    assert client.request(method, path, json=body).status_code == 401
    db.commit.assert_not_awaited()
