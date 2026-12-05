"""Single-worker deployment limits. These request limits are app policy, not vendor quotas."""
from collections import deque
from contextlib import contextmanager
from datetime import datetime, timedelta
from time import monotonic
from math import ceil
import fcntl

from fastapi import Request
from jwt.exceptions import InvalidTokenError

from app.core.exceptions import AppException, error_response
from app.core.reading_dates import KST
from app.core.security import decode_access_token


class RequestLimits:
    def __init__(self):
        self.windows: dict[tuple[str, str], deque[float]] = {}
        self.prune_at = 0.0

    def check(self, keys: list[tuple[str, str, int]], now: float) -> int:
        if now >= self.prune_at:
            self.windows = {key: q for key, q in self.windows.items() if q and q[-1] > now - 60}
            self.prune_at = now + 60
        queues = []
        for group, identity, maximum in keys:
            key = (group, identity)
            if key not in self.windows and len(self.windows) >= 20_000:
                return 60
            queue = self.windows.setdefault(key, deque())
            while queue and queue[0] <= now - 60:
                queue.popleft()
            if len(queue) >= maximum:
                return max(1, ceil(60 - now + queue[0]))
            queues.append(queue)
        for queue in queues:
            queue.append(now)
        return 0


def route_group(method: str, path: str) -> tuple[str, int, int] | None:
    parts = path.rstrip("/").split("/")
    if parts[:3] != ["", "api", "v1"]:
        return None
    route = parts[3:]
    if method == "POST" and route in (["auth", "login"], ["auth", "register"]):
        return route[-1], 10 if route[-1] == "login" else 5, 0
    if route[:1] == ["books"] and method in ("GET", "HEAD"):
        return "books", 30, 20
    if route in (["statistics", "preferences"], ["recommendations"]):
        return "personalization", 15, 8
    if route[:1] == ["library"] and method != "DELETE":
        return "library", 60, 40
    return None


async def limit_request(request: Request, call_next):
    group = route_group(request.method, request.url.path)
    if group is None:
        return await call_next(request)
    name, ip_limit, user_limit = group
    # Uvicorn resolves this only through the configured Caddy peer.
    ip = request.client.host if request.client else "unknown"
    keys = [(name, "ip:" + ip, ip_limit)]
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    if user_limit and scheme.lower() == "bearer" and len(value) <= 4096:
        try:
            user = decode_access_token(value)
        except InvalidTokenError:
            pass
        else:
            keys.append((name, f"user:{user}", user_limit))
    retry = request.app.state.request_limits.check(keys, monotonic())
    if retry:
        return error_response(429, "RATE_LIMITED", "잠시 뒤 다시 시도해 주세요.", headers={"Retry-After": str(retry)})
    return await call_next(request)


@contextmanager
def single_worker(path: str):
    with open(path, "a", encoding="utf-8") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("Production API requires one worker per mounted limiter volume.") from exc
        yield


class UpstreamBudget:
    def __init__(self):
        self.window: deque[float] = deque()
        self.day = None
        self.used = 0
        self.active = 0

    @contextmanager
    def reserve(self, settings):
        if not settings.YES24_LIVE_ENABLED:
            raise AppException(503, "UPSTREAM_UNAVAILABLE", "도서 조회 서비스가 비활성화되어 있습니다.")
        now = monotonic()
        today = datetime.now(KST)
        if self.day != today.date():
            self.day = today.date()
            self.used = 0
        while self.window and self.window[0] <= now - 60:
            self.window.popleft()
        wait = 0
        if self.used >= settings.YES24_DAILY_BUDGET:
            tomorrow = (today + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
            wait = ceil((tomorrow - today).total_seconds())
        elif len(self.window) >= settings.YES24_MINUTE_BUDGET:
            wait = max(1, ceil(60 - now + self.window[0]))
        elif self.active >= settings.YES24_CONCURRENCY:
            wait = 1
        if wait:
            raise AppException(503, "UPSTREAM_UNAVAILABLE", "도서 조회 한도에 도달했습니다.",
                               headers={"Retry-After": str(wait)})
        self.active += 1
        self.used += 1
        self.window.append(now)
        try:
            yield
        finally:
            self.active -= 1


upstream_budget = UpstreamBudget()
