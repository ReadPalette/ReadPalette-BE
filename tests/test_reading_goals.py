from datetime import date
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects.mysql.dml import Insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.reading_dates import period_bounds
from app.core.security import create_access_token
from app.dependencies import auth
from app.main import app
from app.models.user import User
from app.services import reading_goal as service

URL = "/api/v1/goals/yearly"


@pytest.fixture
def goals_client(monkeypatch):
    monkeypatch.setenv("MYSQL_DATABASE", "test_db")
    monkeypatch.setenv("MYSQL_USER", "test_user")
    monkeypatch.setenv("MYSQL_PASSWORD", "test_password")
    monkeypatch.setenv("JWT_SECRET_KEY", "reading-goal-test-secret-key-only")
    get_settings.cache_clear()
    monkeypatch.setattr(service, "today_kst", lambda: date(2026, 1, 1))
    monkeypatch.setattr(auth, "get_user_by_id", AsyncMock(side_effect=lambda db, user_id: User(id=user_id)))
    count = AsyncMock(return_value=[5])
    monkeypatch.setattr(service, "count_buckets", count)

    goals = {}
    db = AsyncMock(spec=AsyncSession)

    def read(statement):
        params = statement.compile().params
        return goals.get((params["user_id_1"], params["year_1"]))

    def write(statement):
        assert isinstance(statement, Insert)
        compiled = statement.compile()
        assert "ON DUPLICATE KEY UPDATE" in str(compiled)
        params = compiled.params
        goals[params["user_id"], params["year"]] = params["target_count"]
        return MagicMock()

    db.scalar.side_effect = read
    db.execute.side_effect = write

    async def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db
    try:
        with TestClient(app) as client:
            yield client, db, count
    finally:
        app.dependency_overrides.pop(get_db)
        get_settings.cache_clear()


def headers(user_id=1):
    token = create_access_token(user_id)
    return {"Authorization": f"Bearer {token}"}


def test_unset_goal_uses_current_kst_year_and_counts_completed(goals_client):
    client, db, count = goals_client
    response = client.get(URL, headers=headers())
    assert response.status_code == 200
    assert response.json() == {
        "year": 2026, "target_count": None, "completed_count": 5, "achievement_percent": None,
    }
    count.assert_awaited_once_with(db=db, user_id=1, buckets=[period_bounds(2026)])
    db.execute.assert_not_awaited()
    db.commit.assert_not_awaited()


def test_upsert_and_isolation_by_user_and_year(goals_client):
    client, db, _ = goals_client
    for target, percent in [(12, 41.7), (2, 250.0), (2, 250.0)]:
        response = client.put(f"{URL}/2026", json={"target_count": target}, headers=headers())
        assert response.status_code == 200
        assert response.json() == {
            "year": 2026, "target_count": target, "completed_count": 5, "achievement_percent": percent,
        }
    assert client.get(f"{URL}?year=2026", headers=headers()).json() == response.json()
    assert client.get(f"{URL}?year=2025", headers=headers()).json()["target_count"] is None
    assert client.get(f"{URL}?year=2026", headers=headers(2)).json()["target_count"] is None

    other = client.put(f"{URL}/2026", json={"target_count": 365}, headers=headers(2))
    assert other.status_code == 200
    assert other.json()["target_count"] == 365
    assert client.get(URL, headers=headers()).json()["target_count"] == 2
    assert db.commit.await_count == 4


@pytest.mark.parametrize("target,completed,percent", [(1, 0, 0.0), (365, 1, 0.3), (32, 1, 3.1), (32, 2, 6.3)])
def test_achievement_rounding(goals_client, target, completed, percent):
    client, _, count = goals_client
    count.return_value = [completed]
    response = client.put(f"{URL}/1900", json={"target_count": target}, headers=headers())
    assert response.status_code == 200
    assert response.json()["achievement_percent"] == percent


@pytest.mark.parametrize("body", [
    {}, {"target_count": None}, {"target_count": 0}, {"target_count": 366},
    {"target_count": "12"}, {"target_count": 12.0}, {"target_count": True},
    {"target_count": 12, "user_id": 2},
])
def test_invalid_target(goals_client, body):
    client, db, _ = goals_client
    response = client.put(f"{URL}/2026", json=body, headers=headers())
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    db.execute.assert_not_awaited()
    db.commit.assert_not_awaited()


@pytest.mark.parametrize("year", ["1899", "9999", "invalid"])
def test_invalid_year(goals_client, year):
    client, db, _ = goals_client
    assert client.get(f"{URL}?year={year}", headers=headers()).status_code == 422
    assert client.put(f"{URL}/{year}", json={"target_count": 1}, headers=headers()).status_code == 422
    db.scalar.assert_not_awaited()
    db.execute.assert_not_awaited()


@pytest.mark.parametrize("authorization", [{}, {"Authorization": "Bearer invalid"}])
def test_requires_valid_jwt(goals_client, authorization):
    client, db, _ = goals_client
    for response in [
        client.get(URL, headers=authorization),
        client.put(f"{URL}/2026", json={"target_count": 1}, headers=authorization),
    ]:
        assert response.status_code == 401
        assert response.headers["WWW-Authenticate"] == "Bearer"
    db.scalar.assert_not_awaited()
    db.execute.assert_not_awaited()
