from datetime import date, datetime
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest

from app.core.reading_dates import daily_buckets, monthly_buckets, period_bounds
from app.dependencies.auth import get_current_user
from app.main import app
from app.models.library_item import ReadingStatus
from app.services import reading_statistics as service
from app.services import library as library_service
from tests.test_library import LIBRARY_URL, USER_ID, library_client

BASE = "/api/v1/statistics"


@pytest.fixture
def stats_client(library_client, monkeypatch):
    client, db = library_client
    monkeypatch.setattr(service, "today_kst", lambda: date(2026, 12, 3))
    monkeypatch.setattr(service.crud, "count_buckets", AsyncMock(side_effect=lambda **kw: [0] * len(kw["buckets"])))
    monkeypatch.setattr(service.crud, "summarize", AsyncMock(return_value=({s.value: 0 for s in ReadingStatus}, 0, None)))
    return client, db


@pytest.mark.parametrize("year,month,days", [(2024,2,29),(2026,2,28),(2026,4,30),(2026,12,31),(1900,2,28),(9998,12,31)])
def test_month_days(stats_client, year, month, days):
    client, db = stats_client
    r = client.get(BASE+"/monthly", params={"year":year,"month":month})
    assert r.status_code == 200
    d = r.json()
    assert d["timezone"] == "Asia/Seoul" and d["completed_count"] == 0
    assert len(d["daily_counts"]) == days
    assert d["daily_counts"][-1] == {"date":f"{year:04d}-{month:02d}-{days:02d}","count":0}
    service.crud.count_buckets.assert_awaited_once_with(db=db,user_id=USER_ID,buckets=daily_buckets(year,month))
    library_service.get_book_detail.assert_not_awaited()


@pytest.mark.parametrize("query,year,month", [({},2026,12),({"month":2},2026,2),({"year":2024},2024,12)])
def test_month_defaults(stats_client,query,year,month):
    client,_ = stats_client
    d = client.get(BASE+"/monthly",params=query).json()
    assert (d["year"],d["month"]) == (year,month)


def test_nonempty_month(stats_client):
    client,_ = stats_client
    service.crud.count_buckets.side_effect = None
    service.crud.count_buckets.return_value = [2,0,3]+[0]*28
    d = client.get(BASE+"/monthly").json()
    assert d["completed_count"] == 5 and d["daily_counts"][2]["count"] == 3


@pytest.mark.parametrize("query,year", [({},2026),({"year":2024},2024),({"year":9998},9998)])
def test_yearly(stats_client,query,year):
    client,db = stats_client
    service.crud.count_buckets.side_effect = None
    service.crud.count_buckets.return_value = [1,2]+[0]*10
    d = client.get(BASE+"/yearly",params=query).json()
    assert d["year"] == year and d["completed_count"] == 3
    assert d["monthly_counts"] == [{"month":i,"count":n} for i,n in enumerate([1,2]+[0]*10,1)]
    service.crud.count_buckets.assert_awaited_once_with(db=db,user_id=USER_ID,buckets=monthly_buckets(year))


def test_summary_empty(stats_client):
    client,db = stats_client
    assert client.get(BASE+"/summary").json() == {"status_counts":{"WANT_TO_READ":0,"READING":0,"COMPLETED":0},"rated_count":0,"avg_rating":None}
    service.crud.summarize.assert_awaited_once_with(db=db,user_id=USER_ID)


def test_summary_rated(stats_client):
    client,_ = stats_client
    service.crud.summarize.return_value = ({"WANT_TO_READ":3,"READING":2,"COMPLETED":5},4,Decimal("4.125"))
    assert client.get(BASE+"/summary").json() == {"status_counts":{"WANT_TO_READ":3,"READING":2,"COMPLETED":5},"rated_count":4,"avg_rating":4.13}
    library_service.get_book_detail.assert_not_awaited()


@pytest.mark.parametrize("path,params", [("monthly",{"year":1899}),("monthly",{"year":9999}),("monthly",{"month":0}),("monthly",{"month":13}),("monthly",{"year":"abc"}),("yearly",{"year":1899}),("yearly",{"year":9999})])
def test_invalid_query(stats_client,path,params):
    client,_ = stats_client
    assert client.get(BASE+"/"+path,params=params).status_code == 422
    service.crud.count_buckets.assert_not_awaited()


@pytest.mark.parametrize("path",["monthly","yearly","summary"])
def test_auth(stats_client,path):
    client,_ = stats_client
    app.dependency_overrides.pop(get_current_user)
    assert client.get(BASE+"/"+path).status_code == 401
    service.crud.count_buckets.assert_not_awaited()
    service.crud.summarize.assert_not_awaited()


@pytest.mark.parametrize("year,month,start,end", [(2026,None,datetime(2025,12,31,15),datetime(2026,12,31,15)),(2026,12,datetime(2026,11,30,15),datetime(2026,12,31,15)),(2024,2,datetime(2024,1,31,15),datetime(2024,2,29,15))])
def test_utc_boundaries(year,month,start,end):
    assert period_bounds(year,month) == (start,end)
    buckets = monthly_buckets(year) if month is None else daily_buckets(year,month)
    assert buckets[0][0] == start and buckets[-1][1] == end
    assert all(a[1] == b[0] for a,b in zip(buckets,buckets[1:]))


@pytest.mark.parametrize("params,year,month", [({"finished_year":2026},2026,None),({"finished_year":2024,"finished_month":2,"status":"COMPLETED"},2024,2)])
def test_library_period(stats_client,params,year,month):
    client,db = stats_client
    library_service.crud.list_owned_items.return_value = ([],0)
    r = client.get(LIBRARY_URL,params=params)
    assert r.status_code == 200 and r.json()["total_count"] == 0
    library_service.crud.list_owned_items.assert_awaited_once_with(db=db,user_id=USER_ID,status=ReadingStatus.COMPLETED,page=1,page_size=20,sort="updated_desc",tag_id=None,finished_range=period_bounds(year,month))


@pytest.mark.parametrize("params", [{"finished_month":2},{"finished_year":1899},{"finished_year":9999},{"finished_year":2026,"finished_month":13},{"finished_year":2026,"status":"READING"},{"finished_year":2026,"status":"WANT_TO_READ"}])
def test_invalid_library_period(stats_client,params):
    client,_ = stats_client
    assert client.get(LIBRARY_URL,params=params).status_code == 422
    library_service.crud.list_owned_items.assert_not_awaited()


@pytest.mark.asyncio
async def test_actual_aggregate_sql_on_synthetic_sqlite():
    # Execute the actual aggregate statements against a minimal synthetic table.
    # This verifies SQL predicate/aggregation semantics, not MySQL dialect or FK behavior.
    from sqlalchemy import create_engine, text
    from app.cruds import reading_statistics as crud

    engine = create_engine("sqlite://")
    try:
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE library_items (user_id INTEGER, status TEXT, finished_at DATETIME, rating NUMERIC)"))
            conn.execute(text("INSERT INTO library_items VALUES (:uid,:status,:finished,:rating)"), [
                {"uid":1,"status":"COMPLETED","finished":"2026-11-30 14:59:59.999999","rating":4},
                {"uid":1,"status":"COMPLETED","finished":"2026-11-30 15:00:00.000000","rating":5},
                {"uid":1,"status":"COMPLETED","finished":"2026-12-01 15:00:00.000000","rating":None},
                {"uid":1,"status":"COMPLETED","finished":"2026-12-31 14:59:59.999999","rating":4.5},
                {"uid":1,"status":"COMPLETED","finished":"2026-12-31 15:00:00.000000","rating":None},
                {"uid":1,"status":"READING","finished":None,"rating":3},
                {"uid":1,"status":"WANT_TO_READ","finished":None,"rating":None},
                {"uid":2,"status":"COMPLETED","finished":"2026-12-01 00:00:00.000000","rating":1},
            ])

            class Adapter:
                async def execute(self, statement):
                    return conn.execute(statement)

            db = Adapter()
            counts = await crud.count_buckets(db,1,daily_buckets(2026,12))
            assert counts == [1,1]+[0]*28+[1]
            yearly = await crud.count_buckets(db,1,monthly_buckets(2026))
            assert yearly == [0]*10+[1,3]
            statuses,rated,avg = await crud.summarize(db,1)
            assert statuses == {"WANT_TO_READ":1,"READING":1,"COMPLETED":5}
            assert rated == 4 and float(avg) == 4.125
            assert await crud.count_buckets(db,999,monthly_buckets(2026)) == [0]*12
            assert await crud.summarize(db,999) == ({"WANT_TO_READ":0,"READING":0,"COMPLETED":0},0,None)
    finally:
        engine.dispose()
