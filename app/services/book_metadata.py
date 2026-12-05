import asyncio
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from functools import lru_cache
from time import monotonic

from pydantic import ConfigDict

from app.clients.yes24 import Yes24Client
from app.core.config import get_settings
from app.schemas.book import BookDetail, BookSummary


class BookMetadata(BookSummary):
    """Normalized fields used in a library response or genre analysis."""

    model_config = ConfigDict(frozen=True)
    total_pages: int | None


DetailLoader = Callable[[], Awaitable[BookDetail]]
MetadataKey = tuple[str, str, int | None, str, int]


class BookMetadataCache:
    """Process-local FIFO cache and in-flight lookups on the worker's event loop."""

    def __init__(self, ttl_seconds: int, max_entries: int):
        self.ttl_seconds = ttl_seconds
        self.max_entries = max_entries
        self._entries: OrderedDict[MetadataKey, tuple[float, BookMetadata]] = OrderedDict()
        self._pending: dict[MetadataKey, asyncio.Future[BookMetadata | None]] = {}
        self._expiry_timer: asyncio.TimerHandle | None = None

    def _expire(self, now: float) -> None:
        while self._entries:
            expires_at, _ = next(iter(self._entries.values()))
            if expires_at > now:
                break
            self._entries.popitem(last=False)

    def _schedule_expiry(self, now: float) -> None:
        if self._expiry_timer is None and self._entries:
            expires_at, _ = next(iter(self._entries.values()))
            self._expiry_timer = asyncio.get_running_loop().call_later(
                max(0, expires_at - now), self._expire_idle_entries,
            )

    def _expire_idle_entries(self) -> None:
        self._expiry_timer = None
        now = monotonic()
        self._expire(now)
        self._schedule_expiry(now)

    async def get(self, key: MetadataKey, load_detail: DetailLoader) -> BookMetadata:
        while True:
            self._expire(monotonic())
            cached = self._entries.get(key)
            if cached is not None:
                return cached[1]

            pending = self._pending.get(key)
            if pending is None:
                break
            result = await asyncio.shield(pending)
            if result is not None:
                return result
            # The original caller was cancelled. Retry with a live caller's client.

        pending = asyncio.get_running_loop().create_future()
        self._pending[key] = pending
        try:
            detail = await load_detail()
            metadata = BookMetadata.model_validate(
                detail.model_dump(include=set(BookMetadata.model_fields))
            )
            now = monotonic()
            self._expire(now)
            if len(self._entries) >= self.max_entries:
                self._entries.popitem(last=False)
            self._entries[key] = (now + self.ttl_seconds, metadata)
            self._schedule_expiry(now)
            pending.set_result(metadata)
            return metadata
        except asyncio.CancelledError:
            pending.set_result(None)
            raise
        except BaseException as exc:
            pending.set_exception(exc)
            # The leader already observes the error even when there were no followers.
            pending.exception()
            raise
        finally:
            del self._pending[key]


@lru_cache(maxsize=1)
def _cache_for(ttl_seconds: int, max_entries: int) -> BookMetadataCache:
    return BookMetadataCache(ttl_seconds, max_entries)


async def get_display_metadata(
    client: Yes24Client, item_id: int, load_detail: DetailLoader,
) -> BookDetail | BookMetadata:
    settings = get_settings()
    ttl = settings.YES24_METADATA_CACHE_TTL_SECONDS
    if not ttl or (settings.APP_ENV == "production" and not settings.YES24_LIVE_ENABLED):
        return await load_detail()

    source = client.client.base_url
    key = (source.scheme, source.host, source.port, source.path, item_id)
    return await _cache_for(ttl, settings.YES24_METADATA_CACHE_MAX_ENTRIES).get(key, load_detail)
