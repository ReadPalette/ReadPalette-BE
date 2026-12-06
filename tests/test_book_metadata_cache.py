import asyncio

import httpx
import pytest

from app.clients.yes24 import Yes24Client
from app.core.exceptions import AppException
from app.schemas.book import BookDetail
from app.services import book_metadata as service
from app.services.book import get_book_detail


def key(item_id):
    return ("https", "catalog.invalid", None, "/", item_id)


def detail(item_id, title="Synthetic book"):
    return BookDetail(
        yes24_item_id=item_id, title=title, category_name="국내도서-SF",
        product_url=f"https://www.yes24.com/product/goods/{item_id}",
        total_pages=300, description="Not needed in the shared metadata cache",
        table_of_contents="Not needed either",
    )


@pytest.mark.asyncio
async def test_hit_expiry_capacity_and_new_process_cache(monkeypatch):
    now = 0
    monkeypatch.setattr(service, "monotonic", lambda: now)
    cache = service.BookMetadataCache(ttl_seconds=10, max_entries=2)
    calls = []

    async def load(item_id):
        calls.append(item_id)
        return detail(item_id)

    async def cached(item_id):
        return await cache.get(key(item_id), lambda: load(item_id))

    first = await cached(1)
    assert first.model_dump() == detail(1).model_dump(include=set(service.BookMetadata.model_fields))
    assert (await cached(1)) is first
    now = 9
    await cached(2)
    assert await cached(1) is first  # Hits do not extend the lifetime.
    now = 10
    assert await cached(1) == first
    await cached(3)
    await cached(2)
    assert calls == [1, 2, 1, 3, 2]
    assert len(cache._entries) == 2

    fresh_worker = service.BookMetadataCache(ttl_seconds=10, max_entries=2)
    assert await fresh_worker.get(key(1), lambda: load(1)) == first
    assert calls[-1] == 1


@pytest.mark.asyncio
async def test_concurrent_misses_share_one_request_and_follower_cancellation():
    cache = service.BookMetadataCache(ttl_seconds=10, max_entries=2)
    started, release = asyncio.Event(), asyncio.Event()
    calls = 0

    async def load():
        nonlocal calls
        calls += 1
        started.set()
        await release.wait()
        return detail(1)

    leader = asyncio.create_task(cache.get(key(1), load))
    await started.wait()
    followers = [asyncio.create_task(cache.get(key(1), load)) for _ in range(10)]
    await asyncio.sleep(0)
    followers[0].cancel()
    with pytest.raises(asyncio.CancelledError):
        await followers[0]
    release.set()
    results = await asyncio.gather(leader, *followers[1:])
    assert calls == 1
    assert all(item is results[0] for item in results)


@pytest.mark.asyncio
async def test_cancelled_leader_leaves_followers_able_to_load():
    cache = service.BookMetadataCache(ttl_seconds=10, max_entries=2)
    started = asyncio.Event()

    async def cancelled_loader():
        started.set()
        await asyncio.Future()

    async def live_loader():
        return detail(1)

    leader = asyncio.create_task(cache.get(key(1), cancelled_loader))
    await started.wait()
    follower = asyncio.create_task(cache.get(key(1), live_loader))
    await asyncio.sleep(0)
    leader.cancel()
    with pytest.raises(asyncio.CancelledError):
        await leader
    assert (await asyncio.wait_for(follower, timeout=1)).yes24_item_id == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [429, 503, 404, 502, "connect"])
async def test_single_flight_propagates_failure_without_caching_it(failure):
    cache = service.BookMetadataCache(ttl_seconds=10, max_entries=2)
    calls = 0
    release = asyncio.Event()

    async def upstream(request):
        nonlocal calls
        calls += 1
        await release.wait()
        if calls == 1:
            if failure == "connect":
                raise httpx.ConnectError("synthetic outage", request=request)
            if failure == 404:
                return httpx.Response(404, json={"success": False, "errorCode": "GOODS_001"})
            return httpx.Response(failure, headers={"Retry-After": "3"})
        return httpx.Response(200, json={
            "success": True, "data": {"items": [{"itemId": 1, "title": "Recovered"}]},
        })

    async with httpx.AsyncClient(
        base_url="https://catalog.invalid/",
        headers={"X-Api-Key": "synthetic-only"},
        transport=httpx.MockTransport(upstream),
    ) as http:
        async def load():
            return await get_book_detail(Yes24Client(http), 1)

        pending = [asyncio.create_task(cache.get(key(1), load)) for _ in range(5)]
        await asyncio.sleep(0)
        release.set()
        errors = await asyncio.gather(*pending, return_exceptions=True)
        assert calls == 1
        assert all(isinstance(error, AppException) for error in errors)
        if failure in (429, 503):
            assert all(error.status_code == 503 and error.headers == {"Retry-After": "3"} for error in errors)
        assert not cache._entries
        assert (await cache.get(key(1), load)).title == "Recovered"
        assert (await cache.get(key(1), load)).title == "Recovered"
        assert calls == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("ttl,env,live", [(0, "development", False), (60, "production", False)])
async def test_display_cache_is_bypassed_when_disabled_or_live_disabled(monkeypatch, ttl, env, live):
    from types import SimpleNamespace

    settings = SimpleNamespace(
        YES24_METADATA_CACHE_TTL_SECONDS=ttl, YES24_METADATA_CACHE_MAX_ENTRIES=2,
        APP_ENV=env, YES24_LIVE_ENABLED=live,
    )
    monkeypatch.setattr(service, "get_settings", lambda: settings)
    calls = 0

    async def load():
        nonlocal calls
        calls += 1
        return detail(1)

    for _ in range(2):
        assert isinstance(await service.get_display_metadata(None, 1, load), BookDetail)
    assert calls == 2


@pytest.mark.asyncio
async def test_expired_metadata_is_removed_even_when_idle(monkeypatch):
    now = 0
    scheduled = []
    monkeypatch.setattr(service, "monotonic", lambda: now)
    loop = asyncio.get_running_loop()

    def call_later(delay, callback):
        scheduled.append((delay, callback))
        return object()

    monkeypatch.setattr(loop, "call_later", call_later)
    cache = service.BookMetadataCache(ttl_seconds=10, max_entries=2)

    async def load():
        return detail(1)

    await cache.get(key(1), load)
    assert len(scheduled) == 1 and scheduled[0][0] == 10
    assert len(cache._entries) == 1
    now = 10
    scheduled[0][1]()
    assert not cache._entries
    assert cache._expiry_timer is None
