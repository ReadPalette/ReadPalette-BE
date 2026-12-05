"""Opt-in integration tests against an empty, disposable MySQL 8.4 schema."""

import asyncio
import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
import jwt
import pymysql
import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import MetaData, Table, inspect, text
from sqlalchemy.exc import DBAPIError

from app.clients.yes24 import Yes24Client, get_yes24_client
from app.core.config import get_settings
from app.core.database import close_db, get_engine
from app.core.security import verify_password
from app.main import app
from app.models import Base

PORT = os.environ.get("READPALETTE_MYSQL_TEST_PORT")
pytestmark = pytest.mark.skipif(not PORT, reason="requires an empty disposable MySQL 8.4 schema")
API = "/api/v1"
PASSWORD = "Synthetic-password-19"
JWT_KEY = "synthetic-readpalette-integration-key-only"


@pytest.fixture(scope="module", autouse=True)
def migrated_database():
    password = os.environ["READPALETTE_MYSQL_TEST_PASSWORD"]
    with pymysql.connect(
        host="127.0.0.1", port=int(PORT), user="root", password=password,
        database="quality_test", connect_timeout=5,
    ) as connection, connection.cursor() as cursor:
        cursor.execute("SELECT VERSION()")
        assert cursor.fetchone()[0].startswith("8.4.")
        cursor.execute("SHOW FULL TABLES")
        assert not cursor.fetchall(), "Integration tests require an empty quality_test schema"

    with pytest.MonkeyPatch.context() as env:
        for key, value in {
            "DB_HOST": "127.0.0.1", "DB_PORT": PORT, "MYSQL_DATABASE": "quality_test",
            "MYSQL_USER": "root", "MYSQL_PASSWORD": password, "JWT_SECRET_KEY": JWT_KEY,
            "YES24_API_KEY": "",
        }.items():
            env.setenv(key, value)
        get_settings.cache_clear()
        cfg = Config("alembic.ini")
        command.upgrade(cfg, "head")
        command.downgrade(cfg, "b7e54c8b1a29")
        with pymysql.connect(
            host="127.0.0.1", port=int(PORT), user="root", password=password,
            database="quality_test",
        ) as connection, connection.cursor() as cursor:
            cursor.execute("SHOW TABLES LIKE 'reading_notes'")
            assert cursor.fetchone() is None
        command.upgrade(cfg, "head")
        yield
        get_settings.cache_clear()


def product(item_id, category="국내도서-SF"):
    return {"itemId": item_id, "title": "합성 도서", "goodsSortNm": category, "pages": 300}


def upstream_response(data):
    return httpx.Response(200, json={"success": True, "data": data})


class MockCatalog:
    def __init__(self):
        self.callback = None

    async def handle(self, request):
        if self.callback is not None:
            response = await self.callback(request)
            if response is not None:
                return response
        path = request.url.path
        params = request.url.params
        if path == "/goods/itemDetail":
            return upstream_response({"items": [product(int(params["query"]))]})
        if path == "/category/list":
            return upstream_response({"data": [{
                "categoryId": "001", "categoryName": "국내도서", "categoryFullPath": "국내도서",
                "categoryUrl": "https://www.yes24.com/product/category/display/001",
            }]})
        if path == "/goods/itemList":
            items = [product(990001)] if params["category"] == "BOOK" else []
        else:
            assert path == "/category/bestseller", path
            items = [product(990002)]
        return upstream_response({
            "items": items, "totalCount": len(items), "currentPage": int(params["page"]),
            "pageSize": int(params["pageSize"]),
        })


@pytest_asyncio.fixture
async def api():
    catalog = MockCatalog()

    async def mock_yes24():
        async with httpx.AsyncClient(
            base_url="https://example.test", transport=httpx.MockTransport(catalog.handle),
            headers={"X-Api-Key": "synthetic-only"},
        ) as client:
            yield Yes24Client(client)

    app.dependency_overrides[get_yes24_client] = mock_yes24
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test",
        ) as client:
            yield client, catalog
    finally:
        app.dependency_overrides.pop(get_yes24_client)
        await close_db()


async def request(client, method, path, expected, headers=None, **kwargs):
    result = await client.request(method, API + path, headers=headers, **kwargs)
    assert result.status_code == expected, (method, path, result.status_code, result.text)
    return result.json() if result.content else None


async def account(client):
    email = f"{uuid4().hex}@example.com"
    credentials = {"email": email, "password": PASSWORD}
    user = await request(client, "POST", "/auth/register", 201, json={**credentials, "nickname": "테스트"})
    token = await request(client, "POST", "/auth/login", 200, json=credentials)
    return user["id"], credentials, {"Authorization": f'Bearer {token["access_token"]}'}


async def add_book(client, headers, product_id, status="READING"):
    item = await request(client, "POST", "/library", 201, headers, json={
        "yes24_item_id": product_id, "status": status,
    })
    return f'/library/{item["id"]}'


@pytest.mark.asyncio
async def test_migration_and_schema(api):
    def compare(connection):
        inspector = inspect(connection)
        migration = MigrationContext.configure(connection)
        assert set(inspector.get_table_names()) - {"alembic_version"} == set(Base.metadata.tables)
        for name, table in Base.metadata.tables.items():
            reflected_table = Table(name, MetaData(), autoload_with=connection, resolve_fks=False)
            columns = reflected_table.columns
            assert set(columns.keys()) == set(table.columns.keys()), name
            for column in table.columns:
                reflected = columns[column.name]
                assert reflected.nullable == column.nullable, (name, column.name)
                assert not migration.impl.compare_type(reflected, column), (name, column.name)
            assert inspector.get_pk_constraint(name)["constrained_columns"] == [
                column.name for column in table.primary_key
            ]
            reflected_fks = {
                (tuple(fk["constrained_columns"]), fk["referred_table"], tuple(fk["referred_columns"]),
                 fk["options"].get("ondelete", "RESTRICT"))
                for fk in inspector.get_foreign_keys(name)
            }
            assert reflected_fks == {
                (tuple(fk.column_keys), fk.referred_table.name,
                 tuple(element.column.name for element in fk.elements), fk.ondelete or "RESTRICT")
                for fk in table.foreign_key_constraints
            }, name
            assert {constraint.name for constraint in table.constraints if constraint.__visit_name__ == "table_or_column_check_constraint"} == {
                constraint["name"] for constraint in inspector.get_check_constraints(name)
            }, name
            reflected_indexes = {index["name"]: index for index in inspector.get_indexes(name)}
            for index in table.indexes:
                assert reflected_indexes[index.name]["column_names"] == [column.name for column in index.columns]
            for constraint in table.constraints:
                if constraint.__visit_name__ == "unique_constraint":
                    assert reflected_indexes[constraint.name]["unique"]
                    assert reflected_indexes[constraint.name]["column_names"] == [
                        column.name for column in constraint.columns
                    ]

    async with get_engine().connect() as connection:
        assert await connection.scalar(text("SELECT version_num FROM alembic_version")) == "e31b6a492cf0"
        await connection.run_sync(compare)


@pytest.mark.asyncio
async def test_auth_hash_and_owner_isolation(api):
    client, _ = api
    uid, credentials, headers = await account(client)
    _, _, other = await account(client)
    duplicate = await request(client, "POST", "/auth/register", 409, json={**credentials, "nickname": "중복"})
    assert duplicate["error"]["code"] == "EMAIL_ALREADY_EXISTS"
    async with get_engine().connect() as db:
        stored = await db.scalar(text("SELECT password_hash FROM users WHERE id=:uid"), {"uid": uid})
        assert stored.startswith("$argon2id$") and verify_password(PASSWORD, stored)
    await request(client, "POST", "/auth/login", 401, json={**credentials, "password": "synthetic-wrong"})
    assert (await request(client, "GET", "/users/me", 200, headers))["id"] == uid
    now = datetime.now(timezone.utc)
    for expiration, key in [
        (now - timedelta(seconds=1), JWT_KEY),
        (now + timedelta(minutes=1), "synthetic-forged-signing-key-only"),
    ]:
        token = jwt.encode({"sub": str(uid), "iat": now - timedelta(minutes=2), "exp": expiration},
                           key, algorithm="HS256")
        await request(client, "GET", "/users/me", 401, {"Authorization": f"Bearer {token}"})
    path = await add_book(client, headers, 910001)
    await request(client, "GET", path, 404, other)
    item_id = int(path.rsplit("/", 1)[1])
    other_user = await request(client, "GET", "/users/me", 200, other)
    for user_id, page, error in [(other_user["id"], 1, 1452), (uid, 0, 3819)]:
        with pytest.raises(DBAPIError) as violation:
            async with get_engine().begin() as db:
                await db.execute(text(
                    "INSERT INTO reading_notes (library_item_id,user_id,text,page,created_at,updated_at) "
                    "VALUES (:item,:user,'synthetic',:page,NOW(),NOW())"
                ), {"item": item_id, "user": user_id, "page": page})
        assert violation.value.orig.args[0] == error
    await request(client, "POST", "/library", 409, headers, json={"yes24_item_id": 910001})
    assert (await request(client, "GET", "/library", 200, other))["total_count"] == 0


@pytest.mark.asyncio
async def test_reading_workflow_statistics_recommendation_and_cascades(api):
    client, _ = api
    uid, _, headers = await account(client)
    path = await add_book(client, headers, 920001, "WANT_TO_READ")
    await request(client, "PATCH", path, 200, headers, json={"status":"READING"})
    progress = await request(client, "PATCH", path + "/progress", 200, headers, json={"current_page":40})
    assert progress["current_page"] == 40
    session = await request(client, "POST", path + "/sessions", 201, headers, json={
        "request_id": str(uuid4()), "pages_read": 10,
    })
    assert session["current_page_after"] == 50
    assert (await request(client, "GET", "/statistics/activity", 200, headers))["today_pages"] == 10
    tag = await request(client, "POST", "/tags", 201, headers, json={"name":"SF"})
    await request(client, "PUT", path + "/tags", 200, headers, json={"tag_ids":[tag["id"]]})
    note = await request(client, "POST", path + "/notes", 201, headers, json={"text":"합성 메모","page":45})
    note_path = f'{path}/notes/{note["id"]}'
    assert (await request(client, "PATCH", note_path, 200, headers, json={"text":"수정"}))["page"] == 45
    assert (await request(client, "GET", path + "/notes", 200, headers))["total_count"] == 1
    await request(client, "DELETE", note_path, 204, headers)
    await request(client, "POST", path + "/notes", 201, headers, json={"text":"연쇄 삭제"})
    completed = await request(client, "PATCH", path, 200, headers, json={"status":"COMPLETED"})
    assert completed["current_page"] == 300
    review = await request(client, "PUT", path + "/review", 200, headers, json={"rating":4.5,"review":"후기"})
    assert (review["rating"],review["review"]) == (4.5,"후기")
    for product_id in (920002, 920003):
        item_path = await add_book(client, headers, product_id, "COMPLETED")
        await request(client, "PUT", item_path + "/review", 200, headers, json={"rating":4.5,"review":None})
    annual = await request(client, "GET", "/statistics/yearly", 200, headers)
    year = annual["year"]
    assert annual["completed_count"] == 3
    assert (await request(client, "GET", "/statistics/monthly", 200, headers))["completed_count"] == 3
    assert (await request(client, "GET", "/statistics/summary", 200, headers))["rated_count"] == 3
    assert (await request(client, "GET", "/goals/yearly", 200, headers))["target_count"] is None
    assert (await request(client, "PUT", f"/goals/yearly/{year}", 200, headers, json={"target_count":2}))["achievement_percent"] == 150
    assert (await request(client, "GET", "/goals/yearly", 200, headers))["target_count"] == 2
    profile = await request(client, "GET", "/statistics/preferences", 200, headers)
    assert profile["categories"][0]["score"] == 88.9 and profile["tags"][0]["count"] == 1
    recommended = await request(client, "GET", "/recommendations", 200, headers)
    assert recommended["strategy"] == "PREFERENCE" and recommended["items"][0]["score"] == 88.9
    await request(client, "DELETE", path, 204, headers)
    assert (await request(client, "GET", "/statistics/activity", 200, headers))["today_pages"] == 0
    async with get_engine().begin() as db:
        for table in ("reading_notes", "reading_sessions", "library_item_tags"):
            assert await db.scalar(text(f"SELECT COUNT(*) FROM {table} WHERE user_id=:uid"), {"uid":uid}) == 0
        await db.execute(text("DELETE FROM users WHERE id=:uid"), {"uid":uid})
        for table in ("library_items", "tags", "reading_goals"):
            assert await db.scalar(text(f"SELECT COUNT(*) FROM {table} WHERE user_id=:uid"), {"uid":uid}) == 0
    await request(client, "GET", "/users/me", 401, headers)


@pytest.mark.asyncio
async def test_concurrent_session_goal_and_tag_updates(api):
    client, _ = api
    _, _, headers = await account(client)
    path = await add_book(client, headers, 930001)
    session = {"request_id":str(uuid4()),"pages_read":30}
    responses = await asyncio.gather(*[
        client.post(API + path + "/sessions", headers=headers, json=session) for _ in range(2)
    ])
    assert sorted(response.status_code for response in responses) == [200,201]
    assert responses[0].json() == responses[1].json()
    assert (await request(client, "GET", path, 200, headers))["current_page"] == 30
    await request(client, "POST", path + "/sessions", 409, headers, json={**session,"pages_read":31})
    await request(client, "POST", path + "/sessions", 422, headers, json={
        "request_id":str(uuid4()),"pages_read":300,
    })
    assert (await request(client, "GET", path, 200, headers))["current_page"] == 30

    for targets in ((10,20), (30,40)):
        await asyncio.gather(*[
            request(client,"PUT","/goals/yearly/2026",200,headers,json={"target_count":target})
            for target in targets
        ])
        goal = await request(client,"GET","/goals/yearly",200,headers,params={"year":2026})
        assert goal["target_count"] in targets
    tags = await asyncio.gather(*[
        client.post(API + "/tags", headers=headers, json={"name":name}) for name in ("SF","sf")
    ])
    assert sorted(result.status_code for result in tags) == [201,409]
    tag_id = next(result.json()["id"] for result in tags if result.status_code == 201)
    await request(client, "PUT", path + "/tags", 200, headers, json={"tag_ids":[tag_id]})
    results = await asyncio.gather(
        client.delete(f"{API}/tags/{tag_id}",headers=headers),
        client.put(API + path + "/tags",headers=headers,json={"tag_ids":[tag_id]}),
    )
    assert results[0].status_code in (204,503)
    assert results[1].status_code in (200,404,503)
    if results[0].status_code == 503:
        await request(client,"DELETE",f"/tags/{tag_id}",204,headers)
    assert (await request(client,"GET",path,200,headers))["tags"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["progress", "complete", "session", "note"])
async def test_library_deletion_proceeds_during_metadata_lookup(api, kind):
    client, catalog = api
    _, _, headers = await account(client)
    path = await add_book(client, headers, 940001)
    started, release = asyncio.Event(), asyncio.Event()

    async def wait_for_deletion(_):
        started.set()
        await release.wait()

    catalog.callback = wait_for_deletion
    method, suffix, body = {
        "progress": ("PATCH","/progress",{"current_page":40}),
        "complete": ("PATCH","",{"status":"COMPLETED"}),
        "session": ("POST","/sessions",{"request_id":str(uuid4()),"pages_read":10}),
        "note": ("POST","/notes",{"text":"합성 메모","page":1}),
    }[kind]
    pending = asyncio.create_task(client.request(method, API + path + suffix, headers=headers, json=body))
    try:
        await asyncio.wait_for(started.wait(), timeout=5)
        await asyncio.wait_for(request(client,"DELETE",path,204,headers), timeout=5)
    finally:
        release.set()
        result = await asyncio.wait_for(pending, timeout=5)
    assert result.status_code == 404, result.text


@pytest.mark.asyncio
async def test_note_patch_preserves_concurrent_fields_and_rechecks_deleted_note(api):
    client, catalog = api
    _, _, headers = await account(client)
    path = await add_book(client, headers, 950001)
    note = await request(client,"POST",path + "/notes",201,headers,json={"text":"처음"})
    note_path = f'{path}/notes/{note["id"]}'
    for page in (20,30):
        started, release = asyncio.Event(), asyncio.Event()

        async def wait_for_change(_):
            started.set()
            await release.wait()

        catalog.callback = wait_for_change
        pending = asyncio.create_task(client.patch(API + note_path, headers=headers,json={"page":page}))
        try:
            await asyncio.wait_for(started.wait(), timeout=5)
            if page == 20:
                await asyncio.wait_for(request(client,"PATCH",note_path,200,headers,json={"text":"동시 수정"}), timeout=5)
            else:
                await asyncio.wait_for(request(client,"DELETE",note_path,204,headers), timeout=5)
        finally:
            release.set()
            response = await asyncio.wait_for(pending, timeout=5)
        if page == 20:
            assert response.status_code == 200 and response.json()["text"] == "동시 수정"
        else:
            assert response.status_code == 404


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["timeout","invalid_json","rate_limit","not_found"])
async def test_yes24_failures_keep_local_data_and_roll_back_required_write(api, failure):
    client, catalog = api
    _, _, headers = await account(client)
    path = await add_book(client, headers, 960001)

    async def fail(request):
        if failure == "timeout":
            raise httpx.ReadTimeout("synthetic timeout", request=request)
        if failure == "invalid_json":
            return httpx.Response(200, text="synthetic invalid JSON")
        if failure == "not_found":
            return httpx.Response(404, json={"success":False,"errorCode":"GOODS_001"})
        return httpx.Response(429, headers={"Retry-After":"7"})

    catalog.callback = fail
    response = await client.patch(API + path + "/progress", headers=headers, json={"current_page":25})
    assert response.status_code == 503 and response.json()["error"]["code"] == "UPSTREAM_UNAVAILABLE"
    if failure == "rate_limit":
        assert response.headers["Retry-After"] == "7"
    item = await request(client,"GET",path,200,headers)
    assert item["current_page"] == 0 and item["status"] == "READING"
    assert item["book"] is None and item["metadata_status"] == "UNAVAILABLE"


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["progress_state", "progress_progress", "complete_progress", "complete_complete"])
async def test_concurrent_state_and_progress_use_latest_record(api, case):
    client, catalog = api
    _, _, headers = await account(client)
    path = await add_book(client, headers, 970001)
    started, release = asyncio.Event(), asyncio.Event()

    async def pause_first_lookup(request):
        if started.is_set():
            return None
        started.set()
        await release.wait()
        book = product(int(request.url.params["query"]))
        if case == "complete_progress":
            book.pop("pages")
        return upstream_response({"items": [book]})

    catalog.callback = pause_first_lookup
    completing = case.startswith("complete")
    suffix, body = ("", {"status": "COMPLETED"}) if completing else ("/progress", {"current_page": 40})
    pending = asyncio.create_task(client.patch(API + path + suffix, headers=headers, json=body))
    try:
        await asyncio.wait_for(started.wait(), timeout=5)
        if case == "progress_state":
            concurrent_path, concurrent_body = path, {"status": "WANT_TO_READ"}
        elif case == "complete_complete":
            concurrent_path, concurrent_body = path, {"status": "COMPLETED"}
        else:
            concurrent_path, concurrent_body = path + "/progress", {"current_page": 60}
        concurrent = await asyncio.wait_for(
            request(client, "PATCH", concurrent_path, 200, headers, json=concurrent_body), timeout=5,
        )
    finally:
        release.set()
        result = await asyncio.wait_for(pending, timeout=5)

    latest = await request(client, "GET", path, 200, headers)
    if case == "progress_state":
        assert result.status_code == 400 and latest["status"] == "WANT_TO_READ"
        assert latest["current_page"] == 0
    else:
        assert result.status_code == 200
        assert latest["status"] == ("COMPLETED" if completing else "READING")
        assert latest["current_page"] == {"progress_progress": 40, "complete_progress": 60,
                                          "complete_complete": 300}[case]
        if case == "complete_complete":
            assert latest["finished_at"] == concurrent["finished_at"] == result.json()["finished_at"]


@pytest.mark.asyncio
async def test_manual_period_moves_statistics_and_goals_without_moving_sessions(api, monkeypatch):
    from app.services import reading_period

    monkeypatch.setattr(reading_period, "utc_now", lambda: datetime(2026, 12, 4, 5))
    client, _ = api
    uid, _, headers = await account(client)
    _, _, other = await account(client)
    path = await add_book(client, headers, 980001)
    item_id = int(path.rsplit("/", 1)[1])
    await request(client, "POST", path + "/sessions", 201, headers, json={
        "request_id": str(uuid4()), "pages_read": 12,
    })
    await request(client, "PATCH", path, 200, headers, json={"status": "COMPLETED"})
    async with get_engine().begin() as db:
        await db.execute(text(
            "UPDATE library_items SET started_at='2025-08-01 05:00:00', "
            "finished_at='2026-12-04 04:00:00' WHERE id=:id"
        ), {"id": item_id})
        session_query = text(
            "SELECT id,reading_date,pages_read,current_page_after,created_at "
            "FROM reading_sessions WHERE user_id=:uid"
        )
        sessions = (await db.execute(session_query, {"uid": uid})).all()

    for year in (2025, 2026):
        await request(client, "PUT", f"/goals/yearly/{year}", 200, headers, json={"target_count": 2})

    async def check_year_month(year, month, count):
        params = {"year": year, "month": month}
        monthly = await request(client, "GET", "/statistics/monthly", 200, headers, params=params)
        yearly = await request(client, "GET", "/statistics/yearly", 200, headers, params={"year": year})
        goal = await request(client, "GET", "/goals/yearly", 200, headers, params={"year": year})
        library = await request(client, "GET", "/library", 200, headers, params={
            "finished_year": year, "finished_month": month,
        })
        assert monthly["completed_count"] == yearly["completed_count"] == library["total_count"] == count
        assert goal["achievement_percent"] == count * 50
        return monthly

    await check_year_month(2026, 12, 1)
    await check_year_month(2025, 8, 0)
    activity = await request(client, "GET", "/statistics/activity", 200, headers)
    endpoint = path + "/reading-period"
    await request(client, "PATCH", endpoint, 404, other, json={"finished_date": "2025-08-20"})
    result = await request(client, "PATCH", endpoint, 200, headers, json={"finished_date": "2025-08-20"})
    assert result["finished_at"] == "2025-08-19T15:00:00Z"
    assert result["started_at"] == "2025-08-01T05:00:00Z"
    assert result["current_page"] == 300 and result["status"] == "COMPLETED"
    old_month = await check_year_month(2026, 12, 0)
    new_month = await check_year_month(2025, 8, 1)
    assert old_month["daily_counts"][3]["count"] == 0
    assert new_month["daily_counts"][19] == {"date": "2025-08-20", "count": 1}

    boundary = await request(client, "PATCH", endpoint, 200, headers, json={"finished_date": "2026-01-01"})
    assert boundary["finished_at"] == "2025-12-31T15:00:00Z"
    jan = await check_year_month(2026, 1, 1)
    assert jan["daily_counts"][0]["count"] == 1
    await check_year_month(2025, 12, 0)
    await request(client, "PATCH", endpoint, 422, headers, json={
        "started_date": "2026-01-02", "finished_date": "2026-01-01",
    })
    assert await request(client, "GET", path, 200, headers) == boundary
    assert await request(client, "PATCH", endpoint, 200, headers, json={"finished_date": "2026-01-01"}) == boundary
    assert await request(client, "GET", "/statistics/activity", 200, headers) == activity
    async with get_engine().connect() as db:
        assert (await db.execute(session_query, {"uid": uid})).all() == sessions
        assert await db.scalar(text("SELECT finished_at FROM library_items WHERE id=:id"), {
            "id": item_id,
        }) == datetime(2025, 12, 31, 15)


@pytest.mark.asyncio
async def test_manual_period_rechecks_status_after_waiting_for_row_lock(api, monkeypatch):
    from app.services import reading_period

    client, _ = api
    _, _, headers = await account(client)
    path = await add_book(client, headers, 980002)
    item_id = int(path.rsplit("/", 1)[1])
    started = asyncio.Event()
    lock_item = reading_period.get_owned_item_for_update

    async def observe_lock(**kwargs):
        started.set()
        return await lock_item(**kwargs)

    monkeypatch.setattr(reading_period, "get_owned_item_for_update", observe_lock)
    async with get_engine().begin() as db:
        await db.execute(text("SELECT id FROM library_items WHERE id=:id FOR UPDATE"), {"id": item_id})
        edit = asyncio.create_task(client.patch(
            API + path + "/reading-period", headers=headers, json={"started_date": "2025-08-01"},
        ))
        await asyncio.wait_for(started.wait(), timeout=5)
        await db.execute(text(
            "UPDATE library_items SET status='WANT_TO_READ', current_page=0, started_at=NULL "
            "WHERE id=:id"
        ), {"id": item_id})
    response = await asyncio.wait_for(edit, timeout=5)
    assert response.status_code == 400
    item = await request(client, "GET", path, 200, headers)
    assert item["status"] == "WANT_TO_READ" and item["started_at"] is None


@pytest.mark.asyncio
async def test_shared_book_cache_does_not_cache_user_profiles_or_page_validation(api, monkeypatch):
    from app.services import book_metadata

    client, catalog = api
    _, _, first = await account(client)
    _, _, second = await account(client)
    completed_ids = (975001, 975002, 975003)
    paths = [await add_book(client, first, item_id, "COMPLETED") for item_id in completed_ids]
    second_path = await add_book(client, second, completed_ids[0], "COMPLETED")
    reading_path = await add_book(client, first, 975004)
    for path in paths:
        await request(client, "PUT", path + "/review", 200, first, json={"rating": 4.5, "review": "first only"})
    await request(client, "PUT", second_path + "/review", 200, second, json={"rating": 1, "review": "second only"})

    pages = 300
    detail_calls = []
    searches = []

    async def upstream(req):
        if req.url.path == "/goods/itemDetail":
            item_id = int(req.url.params["query"])
            detail_calls.append(item_id)
            return upstream_response({"items": [product(item_id) | {"pages": pages}]})
        if req.url.path == "/goods/itemList":
            searches.append(req.url.params["query"])
        return None

    settings = get_settings().model_copy(update={"YES24_METADATA_CACHE_TTL_SECONDS": 60})
    monkeypatch.setattr(book_metadata, "get_settings", lambda: settings)
    book_metadata._cache_for.cache_clear()
    catalog.callback = upstream
    try:
        profile = await request(client, "GET", "/statistics/preferences", 200, first)
        assert profile["categories"][0]["score"] == 88.9
        assert detail_calls == list(completed_ids)
        other_profile = await request(client, "GET", "/statistics/preferences", 200, second)
        assert (other_profile["completed_count"], other_profile["categories"][0]["score"]) == (1, 11.1)
        other_library = await request(client, "GET", second_path, 200, second)
        assert (other_library["rating"], other_library["review"]) == (1, "second only")
        assert detail_calls == list(completed_ids)

        original = await request(client, "GET", "/recommendations", 200, first)
        assert original["strategy"] == "PREFERENCE" and original["items"][0]["score"] == 88.9
        assert detail_calls == list(completed_ids)
        tag = await request(client, "POST", "/tags", 201, first, json={"name": "변경된 태그"})
        await request(client, "PUT", paths[0] + "/review", 200, first, json={"rating": 1.5, "review": None})
        await request(client, "PUT", paths[0] + "/tags", 200, first, json={"tag_ids": [tag["id"]]})
        updated = await request(client, "GET", "/recommendations", 200, first)
        assert updated["items"][0]["score"] == 66.7
        assert tag["name"] in searches
        assert detail_calls == list(completed_ids)
        await request(client, "DELETE", paths[-1], 204, first)
        popular = await request(client, "GET", "/recommendations", 200, first)
        assert popular["strategy"] == "POPULAR" and detail_calls == list(completed_ids)

        assert (await request(client, "GET", reading_path, 200, first))["total_pages"] == 300
        pages = 20
        await request(client, "PATCH", reading_path + "/progress", 422, first, json={"current_page": 40})
        assert detail_calls[-2:] == [975004, 975004]
        assert (await request(client, "GET", reading_path, 200, first))["current_page"] == 0
    finally:
        book_metadata._cache_for.cache_clear()
