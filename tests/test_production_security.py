from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from jwt.exceptions import InvalidTokenError
from pydantic import ValidationError

from app.clients.yes24 import Yes24Client
from app.core import production
from app.core.config import Settings
from app.core.exceptions import AppException


def production_settings(**overrides):
    values = {
        "APP_ENV": "production",
        "PRODUCTION_ALLOWED_HOST": "localhost",
        "MYSQL_DATABASE": "synthetic",
        "MYSQL_USER": "synthetic",
        "MYSQL_PASSWORD": "synthetic-test-password",
        "JWT_SECRET_KEY": "synthetic-only-key-with-over-32-bytes",
    }
    return Settings(_env_file=None, **(values | overrides))


@pytest.mark.parametrize("overrides", [
    {"MYSQL_USER": "root"},
    {"MYSQL_PASSWORD": ""},
    {"JWT_SECRET_KEY": "short"},
    {"PRODUCTION_ALLOWED_HOST": "*"},
    {"YES24_LIVE_ENABLED": True},
    {"YES24_LIVE_ENABLED": True, "YES24_API_KEY": "synthetic"},
])
def test_production_rejects_invalid_settings(overrides):
    with pytest.raises(ValidationError):
        production_settings(**overrides)


def test_rate_limits_expire_and_do_not_consume_other_keys_when_blocked():
    limits = production.RequestLimits()
    assert limits.check([("books", "u1", 1)], 100) == 0
    assert limits.check([("books", "ip", 2), ("books", "u1", 1)], 105) == 55
    assert limits.check([("books", "ip", 2)], 106) == 0
    assert limits.check([("books", "ip", 2)], 107) == 0
    assert limits.check([("books", "ip", 2)], 108) == 58
    assert limits.check([("books", "ip", 2), ("books", "u1", 1)], 166) == 0


def test_rate_limit_ignores_forwarded_headers_and_forged_user_identity(monkeypatch):
    def decode(token):
        if token != "valid":
            raise InvalidTokenError()
        return 1

    monkeypatch.setattr(production, "decode_access_token", decode)
    app = FastAPI()
    app.middleware("http")(production.limit_request)
    app.state.request_limits = production.RequestLimits()

    @app.get("/api/v1/recommendations")
    async def recommendations():
        return []

    with TestClient(app) as client:
        for _ in range(8):
            assert client.get("/api/v1/recommendations", headers={"Authorization": "Bearer valid"}).status_code == 200
        assert client.get("/api/v1/recommendations", headers={"Authorization": "Bearer valid"}).status_code == 429
        for index in range(7):
            response = client.get("/api/v1/recommendations", headers={
                "Authorization": f"Bearer forged-{index}", "X-Forwarded-For": f"203.0.113.{index}",
            })
            assert response.status_code == 200
        response = client.get("/api/v1/recommendations", headers={"X-Forwarded-For": "203.0.113.200"})
        assert response.status_code == 429
        assert response.json()["error"]["code"] == "RATE_LIMITED"
        assert int(response.headers["Retry-After"]) > 0


def test_workers_cannot_share_limiter_volume(tmp_path):
    filename = str(tmp_path / "limiter.lock")
    with production.single_worker(filename):
        with pytest.raises(RuntimeError, match="one worker"), production.single_worker(filename):
            pytest.fail("second worker acquired the lock")
    with production.single_worker(filename):
        pass


def test_outbound_budget_enforces_concurrency_and_daily_quota():
    budget = production.UpstreamBudget()
    settings = production_settings(
        YES24_LIVE_ENABLED=True, YES24_API_KEY="synthetic",
        YES24_DAILY_BUDGET=2, YES24_MINUTE_BUDGET=2, YES24_CONCURRENCY=1,
    )
    with budget.reserve(settings):
        with pytest.raises(AppException) as busy, budget.reserve(settings):
            pytest.fail("concurrent reservation succeeded")
        assert busy.value.status_code == 503 and busy.value.headers == {"Retry-After": "1"}
    with budget.reserve(settings):
        pass
    with pytest.raises(AppException) as quota, budget.reserve(settings):
        pytest.fail("daily reservation exceeded quota")
    assert quota.value.status_code == 503 and int(quota.value.headers["Retry-After"]) >= 1


@pytest.mark.asyncio
async def test_disabled_yes24_never_reaches_transport(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setattr("app.clients.yes24.get_settings", lambda: SimpleNamespace(YES24_LIVE_ENABLED=False))

    def unexpected_call(request):
        pytest.fail("YES24 transport called while disabled")

    async with httpx.AsyncClient(
        base_url="https://books.example.invalid",
        headers={"X-Api-Key": "synthetic-unused"},
        transport=httpx.MockTransport(unexpected_call),
    ) as client:
        with pytest.raises(AppException) as error:
            await Yes24Client(client).get("books")
    assert error.value.status_code == 503
