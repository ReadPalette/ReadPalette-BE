"""Persist YES24 request attempts under the production worker's volume lock."""

import json
import logging
import os
from collections import deque
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import monotonic_ns, time_ns

from app.core.config import Settings, YES24_BASIC_DAILY_LIMIT, YES24_BASIC_SECOND_LIMIT
from app.core.exceptions import AppException
from app.core.reading_dates import KST


logger = logging.getLogger(__name__)
SECOND = 1_000_000_000
MINUTE = 60 * SECOND
FALLBACK_COOLDOWN = 60
STATE_FILENAME = "yes24-budget.json"


def _checksum(payload: dict) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return sha256(encoded).hexdigest()


def _seconds(duration: int) -> int:
    return max(1, (duration + SECOND - 1) // SECOND)


def _local_time(now: int) -> datetime:
    return datetime.fromtimestamp(now // SECOND, KST)


def _midnight(today: datetime) -> int:
    tomorrow = (today + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return int(tomorrow.timestamp()) * SECOND


@dataclass
class BudgetState:
    day: str
    used: int = 0
    recent: list[int] = field(default_factory=list)
    blocked_until: int = 0
    pending: int = 0

    @classmethod
    def load(cls, path: Path, today: date):
        try:
            with path.open(encoding="utf-8") as state_file:
                raw = state_file.read(32_769)
        except FileNotFoundError:
            return cls(today.isoformat())
        if len(raw) > 32_768:
            raise ValueError("Invalid YES24 budget size")
        envelope = json.loads(raw)
        if not isinstance(envelope, dict) or set(envelope) != {"checksum", "state"}:
            raise ValueError("Invalid YES24 budget file")
        payload = envelope["state"]
        previous_fields = {"day", "used", "recent", "blocked_until"}
        if not isinstance(payload, dict) or set(payload) not in (
            previous_fields, previous_fields | {"pending"},
        ):
            raise ValueError("Invalid YES24 budget fields")
        if envelope["checksum"] != _checksum(payload):
            raise ValueError("Invalid YES24 budget checksum")
        state = cls(**payload)

        if (
            date.fromisoformat(state.day).isoformat() != state.day
            or type(state.used) is not int
            or not 0 <= state.used <= YES24_BASIC_DAILY_LIMIT
            or type(state.blocked_until) is not int
            or state.blocked_until < 0
            or type(state.pending) is not int
            or state.pending < 0
            or not isinstance(state.recent, list)
            or len(state.recent) > YES24_BASIC_SECOND_LIMIT * 60
            or any(type(timestamp) is not int or timestamp <= 0 for timestamp in state.recent)
            or state.recent != sorted(state.recent)
        ):
            raise ValueError("Invalid YES24 budget state")
        return state

    def save(self, path: Path) -> None:
        temp_path = None
        try:
            with NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=path.parent, prefix=".yes24-budget-", delete=False,
            ) as state_file:
                temp_path = Path(state_file.name)
                payload = asdict(self)
                json.dump({"checksum": _checksum(payload), "state": payload}, state_file, separators=(",", ":"))
                state_file.flush()
                os.fsync(state_file.fileno())
            os.replace(temp_path, path)
            directory_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)


def _unavailable(message: str, wait: int) -> AppException:
    return AppException(
        503, "UPSTREAM_UNAVAILABLE", message, headers={"Retry-After": str(wait)},
    )


def _retry_after(value: str | None, now: int, fallback: int) -> int:
    if value:
        value = value.strip()
        if value.isascii() and value.isdecimal() and len(value) <= 10:
            return max(1, int(value))
        if len(value) <= 64:
            try:
                retry_at = parsedate_to_datetime(value)
                if retry_at.utcoffset() == timedelta(0) and retry_at.timestamp() * SECOND > now:
                    return _seconds(int(retry_at.timestamp()) * SECOND - now)
            except (TypeError, ValueError, OverflowError):
                pass
    return fallback


class UpstreamBudget:
    def __init__(self):
        self.active = 0
        self.blocked_until = 0
        self.dispatched: deque[int] = deque()
        self.startup_until = 0
        self.storage_failed = False

    def start_worker(self) -> None:
        # An attempt from the previous process may have left just after its reservation.
        self.startup_until = monotonic_ns() + SECOND

    @contextmanager
    def reserve(self, settings: Settings):
        if not settings.YES24_LIVE_ENABLED:
            raise AppException(503, "UPSTREAM_UNAVAILABLE", "도서 조회 서비스가 비활성화되어 있습니다.")

        if self.storage_failed:
            raise _unavailable("도서 조회 한도를 확인할 수 없습니다.", FALLBACK_COOLDOWN)
        now = time_ns()
        tick = monotonic_ns()
        today = _local_time(now)
        path = Path(settings.LIMITER_LOCK_PATH).with_name(STATE_FILENAME)
        while self.dispatched and self.dispatched[0] <= tick - SECOND:
            self.dispatched.popleft()
        try:
            state = BudgetState.load(path, today.date())
            if state.pending != self.active:
                raise ValueError("Unresolved YES24 attempts from a previous worker")
            if state.day > today.date().isoformat():
                raise ValueError("YES24 budget date is in the future")
            if state.day != today.date().isoformat():
                state.day = today.date().isoformat()
                state.used = 0
            state.recent = [timestamp for timestamp in state.recent if timestamp > now - MINUTE]
            last_second = [timestamp for timestamp in state.recent if timestamp > now - SECOND]
            wait = max(state.blocked_until, self.blocked_until) - now
            if state.used >= settings.YES24_DAILY_BUDGET:
                wait = max(wait, _midnight(today) - now)
            if len(state.recent) >= settings.YES24_MINUTE_BUDGET:
                wait = max(wait, state.recent[-settings.YES24_MINUTE_BUDGET] + MINUTE - now)
            if len(last_second) >= settings.YES24_SECOND_BUDGET:
                wait = max(wait, last_second[-settings.YES24_SECOND_BUDGET] + SECOND - now)
            if len(self.dispatched) >= settings.YES24_SECOND_BUDGET:
                wait = max(wait, self.dispatched[-settings.YES24_SECOND_BUDGET] + SECOND - tick)
            wait = max(wait, self.startup_until - tick)
            if self.active >= settings.YES24_CONCURRENCY:
                wait = max(wait, SECOND)
            if wait > 0:
                raise _unavailable("도서 조회 한도에 도달했습니다.", _seconds(wait))

            state.used += 1
            state.pending += 1
            state.recent.append(now)
            state.recent.sort()
            state.save(path)
        except (OSError, TypeError, ValueError, RecursionError) as exc:
            logger.error("YES24 budget storage unavailable (%s)", type(exc).__name__)
            raise _unavailable("도서 조회 한도를 확인할 수 없습니다.", FALLBACK_COOLDOWN) from exc

        self.dispatched.append(monotonic_ns())
        self.active += 1
        try:
            yield
        finally:
            # A failed write leaves the reservation open on disk. A new worker
            # cannot admit traffic while the previous response is unresolved.
            if not self.storage_failed:
                try:
                    state = BudgetState.load(path, today.date())
                    if state.pending != self.active:
                        raise ValueError("Inconsistent pending YES24 attempts")
                    state.blocked_until = max(state.blocked_until, self.blocked_until)
                    state.pending -= 1
                    state.save(path)
                except (OSError, TypeError, ValueError, RecursionError) as exc:
                    self.storage_failed = True
                    logger.error("Could not finalize YES24 budget state (%s)", type(exc).__name__)
            self.active -= 1

    def pause_after_429(self, retry_after: str | None, *, daily: bool) -> int:
        now = time_ns()
        wait = _retry_after(retry_after, now, 0 if daily else FALLBACK_COOLDOWN)
        deadline = now + wait * SECOND
        if daily:
            deadline = max(deadline, _midnight(_local_time(now)))
        self.blocked_until = max(self.blocked_until, deadline)
        # The reservation records this deadline and clears pending in one write.
        return _seconds(self.blocked_until - now)


upstream_budget = UpstreamBudget()
