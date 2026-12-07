"""Rate limiting primitives.

``SearchLimiter`` governs Soulseek searches globally:
  * at most ``max_concurrent`` searches in flight,
  * at least ``min_gap`` seconds between search starts,
  * a token bucket allowing ``per_hour`` searches per hour with a ``burst`` allowance.

User-initiated work has priority: background acquisitions (watch retries) wait while
any user acquisition is waiting, and callers can ask whether there is spare capacity
before scheduling background work at all.

Time is injectable so the limiter is deterministic under test.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

Clock = Callable[[], float]
_EPS = 1e-6
_MIN_SLEEP = 0.01
Sleep = Callable[[float], Awaitable[None]]


class SearchLimiter:
    def __init__(
        self,
        max_concurrent: int = 2,
        min_gap: float = 2.0,
        per_hour: int = 200,
        burst: int = 10,
        clock: Clock = time.monotonic,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._clock = clock
        self._sleep = sleep
        self.max_concurrent = max_concurrent
        self.min_gap = min_gap
        self.per_hour = per_hour
        self.burst = burst
        self.tokens = float(burst)
        self.active = 0
        self.user_waiting = 0
        self.background_waiting = 0
        self._last_refill = clock()
        self._last_start: float | None = None
        self.total_started = 0

    def reconfigure(self, max_concurrent: int, min_gap: float, per_hour: int, burst: int) -> None:
        self._refill(self._clock())
        self.max_concurrent = max_concurrent
        self.min_gap = min_gap
        self.per_hour = per_hour
        self.burst = burst
        self.tokens = min(self.tokens, float(burst))

    @property
    def rate(self) -> float:
        return self.per_hour / 3600.0

    def _refill(self, now: float) -> None:
        elapsed = max(0.0, now - self._last_refill)
        self.tokens = min(float(self.burst), self.tokens + elapsed * self.rate)
        self._last_refill = now

    def _wait_time(self, now: float, background: bool) -> float:
        if background and self.user_waiting > 0:
            return 0.5
        if self.active >= self.max_concurrent:
            return 0.25
        waits = [0.0]
        if self._last_start is not None:
            waits.append(self._last_start + self.min_gap - now)
        if self.tokens < 1.0 - _EPS:
            waits.append((1.0 - self.tokens) / self.rate if self.rate > 0 else 60.0)
        wait = max(waits)
        return wait if wait > _EPS else 0.0

    def has_spare_capacity(self) -> bool:
        """True when background work may start without delaying user work."""
        self._refill(self._clock())
        return (
            self.user_waiting == 0
            and self.active < self.max_concurrent
            and self.tokens >= max(1.0, self.burst / 2)
        )

    async def acquire(self, background: bool = False) -> None:
        if background:
            self.background_waiting += 1
        else:
            self.user_waiting += 1
        try:
            while True:
                now = self._clock()
                self._refill(now)
                wait = self._wait_time(now, background)
                if wait <= 0:
                    self.tokens = max(0.0, self.tokens - 1.0)
                    self.active += 1
                    self._last_start = now
                    self.total_started += 1
                    return
                await self._sleep(min(max(wait, _MIN_SLEEP), 1.0))
        finally:
            if background:
                self.background_waiting -= 1
            else:
                self.user_waiting -= 1

    def release(self) -> None:
        self.active = max(0, self.active - 1)

    @asynccontextmanager
    async def slot(self, background: bool = False) -> AsyncIterator[None]:
        await self.acquire(background)
        try:
            yield
        finally:
            self.release()

    def snapshot(self) -> dict[str, float | int]:
        self._refill(self._clock())
        return {
            "active": self.active,
            "tokens": round(self.tokens, 2),
            "burst": self.burst,
            "per_hour": self.per_hour,
            "user_waiting": self.user_waiting,
            "background_waiting": self.background_waiting,
            "total_started": self.total_started,
        }


class Throttle:
    """Minimum interval between calls (e.g. lrclib politeness, Spotify pacing)."""

    def __init__(self, min_interval: float, clock: Clock = time.monotonic, sleep: Sleep = asyncio.sleep) -> None:
        self.min_interval = min_interval
        self._clock = clock
        self._sleep = sleep
        self._next = 0.0
        self._lock = asyncio.Lock()

    async def wait(self) -> None:
        async with self._lock:
            now = self._clock()
            if now < self._next:
                await self._sleep(self._next - now)
                now = self._clock()
            self._next = now + self.min_interval

    def penalize(self, seconds: float) -> None:
        """Push the next allowed call out (e.g. after a 429 Retry-After)."""
        self._next = max(self._next, self._clock() + seconds)


def backoff_delay(attempt: int, base: float = 5.0, cap: float = 300.0) -> float:
    """Exponential backoff capped at ``cap`` seconds (default 5 minutes)."""
    return float(min(cap, base * (2 ** max(0, attempt))))
