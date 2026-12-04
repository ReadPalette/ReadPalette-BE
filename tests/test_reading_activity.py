from datetime import date, timedelta
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import create_access_token
from app.dependencies import auth
from app.main import app
from app.models.user import User
from app.services import reading_statistics as service

URL = "/api/v1/statistics/activity"


@pytest.fixture
def activity_client(monkeypatch):
    monkeypatch.setenv("MYSQL_DATABASE", "test_db")
    monkeypatch.setenv("MYSQL_USER", "test_user")
    monkeypatch.setenv("MYSQL_PASSWORD", "test_password")
    monkeypatch.setenv("JWT_SECRET_KEY", "reading-activity-test-secret-only")
    get_settings.cache_clear()
    monkeypatch.setattr(
        auth, "get_user_by_id", AsyncMock(side_effect=lambda db, user_id: User(id=user_id)),
    )

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    try:
        with engine.begin() as connection:
            connection.execute(text(
                "CREATE TABLE reading_sessions (user_id INTEGER, library_item_id INTEGER, "
                "reading_date DATE, pages_read INTEGER)"
            ))

            async def override_db():
                yield db

            async def execute(statement):
                return connection.execute(statement)

            db = AsyncMock()
            db.execute.side_effect = execute
            app.dependency_overrides[get_db] = override_db
            with TestClient(app) as client:
                yield client, connection, db
    finally:
        app.dependency_overrides.pop(get_db)
        engine.dispose()
        get_settings.cache_clear()


def headers(user_id=1):
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def add_sessions(connection, sessions):
    connection.execute(text(
        "INSERT INTO reading_sessions VALUES (:user_id, :item_id, :day, :pages)"
    ), [
        {"user_id": user_id, "item_id": item_id, "day": day, "pages": pages}
        for user_id, item_id, day, pages in sessions
    ])


@pytest.mark.parametrize("today,first_day", [
    (date(2026, 1, 1), date(2025, 12, 19)),
    (date(2024, 3, 1), date(2024, 2, 17)),
    (date(2026, 5, 1), date(2026, 4, 18)),
])
def test_activity_window_and_empty_user(activity_client, monkeypatch, today, first_day):
    client, connection, _ = activity_client
    monkeypatch.setattr(service, "today_kst", lambda: today)
    add_sessions(connection, [
        (1, 1, today, 7),
        (1, 1, first_day, 5),
        (1, 1, first_day - timedelta(days=1), 3),
        (1, 1, today + timedelta(days=1), 99),
        (2, 2, today + timedelta(days=1), 99),
    ])

    result = client.get(URL, headers=headers())
    assert result.status_code == 200
    days = [(first_day + timedelta(days=offset)).isoformat() for offset in range(14)]
    assert result.json() == {
        "timezone": "Asia/Seoul",
        "as_of": today.isoformat(),
        "today_pages": 7,
        "today_logged": True,
        "total_pages_read": 15,
        "streak": 1,
        "longest_streak": 2,
        "pages_last_14": [
            {"date": day, "pages": pages} for day, pages in zip(days, [5] + [0] * 12 + [7])
        ],
    }
    empty = client.get(URL, headers=headers(2))
    assert empty.status_code == 200
    assert empty.json() == {
        "timezone": "Asia/Seoul",
        "as_of": today.isoformat(),
        "today_pages": 0,
        "today_logged": False,
        "total_pages_read": 0,
        "streak": 0,
        "longest_streak": 0,
        "pages_last_14": [{"date": day, "pages": 0} for day in days],
    }


@pytest.mark.parametrize("days_ago,today_pages,streak", [
    (0, 21, 2), (1, 0, 2), (2, 0, 0),
])
def test_daily_sum_and_streaks(activity_client, monkeypatch, days_ago, today_pages, streak):
    client, connection, _ = activity_client
    today = date(2026, 12, 4)
    monkeypatch.setattr(service, "today_kst", lambda: today)
    latest = today - timedelta(days=days_ago)
    add_sessions(connection, [
        (1, 1, latest, 4),
        (1, 1, latest, 7),
        (1, 2, latest, 10),
        (1, 2, latest - timedelta(days=1), 3),
        (1, 2, latest - timedelta(days=3), 2),
        (2, 3, latest, 80),
        *[(1, 1, today - timedelta(days=offset), 1) for offset in range(20, 25)],
    ])

    response = client.get(URL, headers=headers())
    assert response.status_code == 200
    result = response.json()
    assert result["today_pages"] == today_pages
    assert result["today_logged"] is (days_ago == 0)
    assert result["total_pages_read"] == 31
    assert result["streak"] == streak
    assert result["longest_streak"] == 5
    assert result["pages_last_14"][-1 - days_ago] == {"date": latest.isoformat(), "pages": 21}

    other = client.get(URL, headers=headers(2))
    assert other.status_code == 200
    assert other.json()["total_pages_read"] == 80
    assert other.json()["longest_streak"] == 1


@pytest.mark.parametrize("authorization", [{}, {"Authorization": "Bearer invalid"}])
def test_activity_requires_valid_jwt(activity_client, authorization):
    client, _, db = activity_client
    response = client.get(URL, headers=authorization)
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert response.json()["error"]["code"] == "UNAUTHORIZED"
    db.execute.assert_not_awaited()
