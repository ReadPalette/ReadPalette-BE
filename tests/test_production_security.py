import asyncio
import json
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from jwt.exceptions import InvalidTokenError
from pydantic import ValidationError

from app.clients.yes24 import Yes24Client
from app.core import production, yes24_budget
from app.core.reading_dates import KST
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
    {"YES24_DAILY_BUDGET": 20_001},
    {"YES24_SECOND_BUDGET": 11},
    {"YES24_MINUTE_BUDGET": 601},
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


@pytest.fixture
def clock(monkeypatch):
    value = datetime(2026, 12, 4, 23, 59, 56, tzinfo=KST)
    clock = SimpleNamespace(now=int(value.timestamp()) * yes24_budget.SECOND)
    monkeypatch.setattr(yes24_budget, "time_ns", lambda: clock.now)
    monkeypatch.setattr(yes24_budget, "monotonic_ns", lambda: clock.now)
    return clock


@pytest.fixture
def live_settings(tmp_path):
    def make(**overrides):
        values = {
            "LIMITER_LOCK_PATH": str(tmp_path / "limiter.lock"),
            "YES24_LIVE_ENABLED": True,
            "YES24_API_KEY": "synthetic-only",
            "YES24_DAILY_BUDGET": 18_000,
            "YES24_SECOND_BUDGET": 8,
            "YES24_MINUTE_BUDGET": 480,
            "YES24_CONCURRENCY": 4,
        }
        return production_settings(**(values | overrides))

    return make


def reserve(budget, settings):
    with budget.reserve(settings):
        pass


def assert_blocked(budget, settings, retry_after):
    with pytest.raises(AppException) as blocked:
        reserve(budget, settings)
    assert blocked.value.status_code == 503
    assert blocked.value.code == "UPSTREAM_UNAVAILABLE"
    assert blocked.value.headers == {"Retry-After": str(retry_after)}


def test_rolling_second_and_minute_survive_new_worker(clock, live_settings):
    budget = yes24_budget.UpstreamBudget()
    settings = live_settings(YES24_MINUTE_BUDGET=9)
    for _ in range(8):
        reserve(budget, settings)
    assert_blocked(budget, settings, 1)

    restarted = yes24_budget.UpstreamBudget()
    clock.now += yes24_budget.SECOND - 1
    assert_blocked(restarted, settings, 1)
    clock.now += 1
    reserve(restarted, settings)
    assert_blocked(restarted, settings, 59)
    clock.now += 59 * yes24_budget.SECOND
    reserve(restarted, settings)


def test_daily_usage_survives_restart_and_resets_at_kst_midnight(clock, live_settings, tmp_path):
    settings = live_settings(
        YES24_DAILY_BUDGET=2, YES24_MINUTE_BUDGET=2, YES24_SECOND_BUDGET=2,
    )
    budget = yes24_budget.UpstreamBudget()
    reserve(budget, settings)
    reserve(budget, settings)

    restarted = yes24_budget.UpstreamBudget()
    assert_blocked(restarted, settings, 60)
    clock.now += 4 * yes24_budget.SECOND
    # The daily quota resets at midnight. The rolling minute still applies.
    assert_blocked(restarted, settings, 56)
    clock.now += 56 * yes24_budget.SECOND
    reserve(restarted, settings)

    state_file = tmp_path / yes24_budget.STATE_FILENAME
    state = yes24_budget.BudgetState.load(state_file, datetime.now(KST).date())
    assert (state.day, state.used) == ("2026-12-05", 1)
    assert "synthetic-only" not in state_file.read_text()
    assert state_file.stat().st_mode & 0o777 == 0o600


def test_midnight_resets_daily_counter_before_the_next_request(clock, live_settings):
    budget = yes24_budget.UpstreamBudget()
    settings = live_settings(YES24_DAILY_BUDGET=1, YES24_MINUTE_BUDGET=1, YES24_SECOND_BUDGET=1)
    clock.now -= 60 * yes24_budget.SECOND
    reserve(budget, settings)
    clock.now += 64 * yes24_budget.SECOND - 1
    assert_blocked(budget, settings, 1)
    clock.now += 1
    reserve(budget, settings)


def test_slow_storage_does_not_shift_the_live_dispatch_window(clock, live_settings, monkeypatch):
    budget = yes24_budget.UpstreamBudget()
    settings = live_settings(YES24_SECOND_BUDGET=1)
    save = yes24_budget.BudgetState.save

    def slow_save(state, path):
        save(state, path)
        if state.pending:
            clock.now += 2 * yes24_budget.SECOND

    monkeypatch.setattr(yes24_budget.BudgetState, "save", slow_save)
    reserve(budget, settings)
    assert_blocked(budget, settings, 1)


def test_concurrency_limit_independent_of_second_budget(clock, live_settings):
    budget = yes24_budget.UpstreamBudget()
    settings = live_settings(YES24_CONCURRENCY=1)
    with budget.reserve(settings):
        assert_blocked(budget, settings, 1)
    reserve(budget, settings)


def test_restart_waits_one_second_for_inflight_predecessor(clock, live_settings):
    budget = yes24_budget.UpstreamBudget()
    budget.start_worker()
    settings = live_settings()
    assert_blocked(budget, settings, 1)
    clock.now += yes24_budget.SECOND
    reserve(budget, settings)


@pytest.mark.parametrize("contents", ["", "{invalid", '{"day":"2026-12-04","used":0}'])
def test_corrupt_state_is_retained_and_fails_closed(clock, live_settings, tmp_path, contents):
    path = tmp_path / yes24_budget.STATE_FILENAME
    path.write_text(contents)
    assert_blocked(yes24_budget.UpstreamBudget(), live_settings(), 60)
    assert path.read_text() == contents


def test_modified_usage_with_stale_checksum_is_not_reset(clock, live_settings, tmp_path):
    budget = yes24_budget.UpstreamBudget()
    settings = live_settings()
    reserve(budget, settings)
    path = tmp_path / yes24_budget.STATE_FILENAME
    damaged = path.read_text().replace('"used":1', '"used":0')
    path.write_text(damaged)
    assert_blocked(yes24_budget.UpstreamBudget(), settings, 60)
    assert path.read_text() == damaged


@pytest.fixture
def mock_production(monkeypatch, live_settings):
    def setup(budget, **overrides):
        monkeypatch.setenv("APP_ENV", "production")
        settings = live_settings(**overrides)
        monkeypatch.setattr("app.clients.yes24.get_settings", lambda: settings)
        monkeypatch.setattr("app.clients.yes24.upstream_budget", budget)
        return settings

    return setup


def mock_client(transport):
    return httpx.AsyncClient(
        base_url="https://books.example.invalid", transport=httpx.MockTransport(transport),
        headers={"X-Api-Key": "synthetic-only"},
    )


@pytest.mark.asyncio
async def test_fast_responses_still_respect_rolling_second(clock, mock_production):
    mock_production(yes24_budget.UpstreamBudget())
    calls = 0

    async def upstream(request):
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={"success": True, "data": {}})

    async with mock_client(upstream) as client:
        outcomes = await asyncio.gather(
            *(Yes24Client(client).get("books") for _ in range(9)), return_exceptions=True,
        )
    assert outcomes[:8] == [{}] * 8
    assert isinstance(outcomes[8], AppException)
    assert outcomes[8].status_code == 503 and calls == 8


@pytest.mark.asyncio
async def test_storage_error_blocks_transport(clock, mock_production, monkeypatch):
    mock_production(yes24_budget.UpstreamBudget())

    def fail(*args):
        raise OSError("synthetic storage error")

    monkeypatch.setattr(yes24_budget.os, "replace", fail)
    async with mock_client(lambda request: pytest.fail("unexpected outbound request")) as client:
        with pytest.raises(AppException) as error:
            await Yes24Client(client).get("books")
    assert error.value.status_code == 503


@pytest.mark.asyncio
async def test_timeout_and_failure_are_charged(clock, mock_production, tmp_path):
    mock_production(yes24_budget.UpstreamBudget())
    calls = 0

    def upstream(request):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ReadTimeout("synthetic timeout", request=request)
        return httpx.Response(503)

    async with mock_client(upstream) as client:
        for _ in range(2):
            with pytest.raises(AppException) as error:
                await Yes24Client(client).get("books")
            assert error.value.status_code == 503
    state = yes24_budget.BudgetState.load(tmp_path / yes24_budget.STATE_FILENAME, datetime.now(KST).date())
    assert state.used == calls == 2


@pytest.mark.parametrize("header,code,delay", [
    ("12", "RATE_001", 12),
    ("http-date", "RATE_001", 18),
    ("0", "RATE_001", 1),
    (None, "RATE_001", 60),
    ("bad", "RATE_001", 60),
    (None, "RATE_002", 4),
    ("1", "RATE_002", 4),
    ("10", "RATE_002", 10),
])
@pytest.mark.asyncio
async def test_upstream_429_pauses_next_attempts_even_after_restart(
    clock, mock_production, header, code, delay,
):
    mock_production(yes24_budget.UpstreamBudget())
    calls = 0
    if header == "http-date":
        header = format_datetime(datetime.fromtimestamp(clock.now / yes24_budget.SECOND, timezone.utc) + timedelta(seconds=18), usegmt=True)

    def upstream(request):
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, headers={} if header is None else {"Retry-After": header}, json={"errorCode": code})
        return httpx.Response(200, json={"success": True, "data": {}})

    async with mock_client(upstream) as client:
        with pytest.raises(AppException) as error:
            await Yes24Client(client).get("books")
        assert error.value.status_code == 503
        assert error.value.headers == {"Retry-After": str(delay)}
        mock_production(yes24_budget.UpstreamBudget())
        clock.now += delay * yes24_budget.SECOND - 1
        with pytest.raises(AppException) as blocked:
            await Yes24Client(client).get("books")
        assert blocked.value.headers == {"Retry-After": "1"}
        assert calls == 1
        clock.now += 1
        assert await Yes24Client(client).get("books") == {}
    assert calls == 2


@pytest.mark.asyncio
async def test_failed_429_finalize_blocks_transport_after_restart(
    clock, mock_production, monkeypatch, tmp_path,
):
    budget = yes24_budget.UpstreamBudget()
    mock_production(budget)
    save = yes24_budget.BudgetState.save

    def fail_cooldown_save(state, path):
        if state.blocked_until:
            raise OSError("synthetic cooldown write failure")
        save(state, path)

    monkeypatch.setattr(yes24_budget.BudgetState, "save", fail_cooldown_save)
    calls = 0

    def upstream(request):
        nonlocal calls
        calls += 1
        return httpx.Response(429, headers={"Retry-After": "1"}, json={"errorCode": "RATE_002"})

    async with mock_client(upstream) as client:
        with pytest.raises(AppException) as error:
            await Yes24Client(client).get("books")
        assert error.value.headers == {"Retry-After": "4"}
        assert budget.storage_failed
        state = yes24_budget.BudgetState.load(tmp_path / yes24_budget.STATE_FILENAME, datetime.now(KST).date())
        assert state.pending == 1
        assert state.blocked_until == 0

        # Disk writes recover, but a worker cannot know the missing cooldown.
        monkeypatch.setattr(yes24_budget.BudgetState, "save", save)
        mock_production(yes24_budget.UpstreamBudget())
        clock.now += 120 * yes24_budget.SECOND
        with pytest.raises(AppException) as blocked:
            await Yes24Client(client).get("books")
        assert blocked.value.status_code == 503
        assert blocked.value.code == "UPSTREAM_UNAVAILABLE"
    assert calls == 1


def test_budget_loads_previous_state_and_closes_overlapping_reservations(clock, live_settings, tmp_path):
    state = {"day": "2026-12-04", "used": 17, "recent": [], "blocked_until": 0}
    path = tmp_path / yes24_budget.STATE_FILENAME
    path.write_text(json.dumps({"checksum": yes24_budget._checksum(state), "state": state}))

    budget = yes24_budget.UpstreamBudget()
    settings = live_settings()
    with budget.reserve(settings):
        with budget.reserve(settings):
            assert yes24_budget.BudgetState.load(path, datetime.now(KST).date()).pending == 2
        assert yes24_budget.BudgetState.load(path, datetime.now(KST).date()).pending == 1
    updated = yes24_budget.BudgetState.load(path, datetime.now(KST).date())
    assert (updated.used, updated.pending) == (19, 0)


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


@pytest.mark.asyncio
async def test_metadata_cache_charges_one_miss_and_never_bypasses_upstream_budget(
    clock, mock_production, monkeypatch,
):
    from app.services import book_metadata
    from app.services.book import get_book_detail

    settings = mock_production(yes24_budget.UpstreamBudget())
    settings.YES24_METADATA_CACHE_TTL_SECONDS = 10
    monkeypatch.setattr(book_metadata, "get_settings", lambda: settings)
    book_metadata._cache_for.cache_clear()
    calls = []

    async def upstream(request):
        item_id = int(request.url.params["query"])
        calls.append(item_id)
        return httpx.Response(200, json={
            "success": True, "data": {"items": [{"itemId": item_id, "title": "Synthetic"}]},
        })

    try:
        async with mock_client(upstream) as http:
            client = Yes24Client(http)

            async def read(item_id):
                return await book_metadata.get_display_metadata(
                    client, item_id, lambda: get_book_detail(client, item_id),
                )

            assert (await read(1)).yes24_item_id == 1
            for _ in range(10):
                assert (await read(1)).yes24_item_id == 1
            for item_id in range(2, 9):
                await read(item_id)
            with pytest.raises(AppException) as blocked:
                await read(9)
            assert blocked.value.status_code == 503
            assert blocked.value.headers["Retry-After"] == "1"
            assert calls == list(range(1, 9))
    finally:
        book_metadata._cache_for.cache_clear()
