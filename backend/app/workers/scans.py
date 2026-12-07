"""Debounced Navidrome (and optional slskd share) scans.

A scan runs once a batch of completions settles: after ``scan_debounce`` seconds
without a new completion, or at most ``scan_max_wait`` seconds after the first
completion of the batch. If Navidrome is down the batch is kept and retried.
"""

from __future__ import annotations

import asyncio
import time
from typing import TYPE_CHECKING, Any

from app.core.events import bus
from app.core.logging import get_logger
from app.services.errors import ServiceError, ServiceUnavailable

if TYPE_CHECKING:
    from app.core.context import AppContext

log = get_logger("scans")


class ScanDebouncer:
    def __init__(self, ctx: AppContext, clock: Any = time.monotonic) -> None:
        self.ctx = ctx
        self._clock = clock
        self.first_pending: float | None = None
        self.last_completion: float | None = None
        self.pending_count = 0
        self.last_scan: dict[str, Any] = {}

    def notify(self) -> None:
        now = self._clock()
        if self.first_pending is None:
            self.first_pending = now
        self.last_completion = now
        self.pending_count += 1

    def due(self) -> bool:
        if self.first_pending is None or self.last_completion is None:
            return False
        s = self.ctx.settings.current
        now = self._clock()
        return now - self.last_completion >= s.scan_debounce or now - self.first_pending >= s.scan_max_wait

    async def scan_navidrome(self, reason: str) -> bool:
        try:
            await self.ctx.navidrome.start_scan()
            self.ctx.health.report_ok("navidrome")
        except ServiceUnavailable as exc:
            self.ctx.health.report_failure("navidrome", exc)
            log.warning("navidrome scan postponed: %s", exc)
            return False
        except ServiceError as exc:
            log.error("navidrome scan failed: %s", exc)
            return False
        self.last_scan["navidrome"] = {"at": time.time(), "reason": reason}
        log.info("navidrome scan triggered (%s)", reason)
        bus.publish("scan", {"service": "navidrome", "reason": reason})
        return True

    async def scan_slskd(self, reason: str) -> bool:
        try:
            await self.ctx.slskd.rescan_shares()
        except ServiceError as exc:
            log.warning("slskd share scan failed: %s", exc)
            return False
        self.last_scan["slskd"] = {"at": time.time(), "reason": reason}
        log.info("slskd share scan triggered (%s)", reason)
        bus.publish("scan", {"service": "slskd", "reason": reason})
        return True

    async def flush(self) -> None:
        count = self.pending_count
        ok = await self.scan_navidrome(f"{count} new track(s)")
        if not ok:
            return  # keep the batch; retried next tick
        if self.ctx.settings.current.slskd_share_scan:
            await self.scan_slskd(f"{count} new track(s)")
        self.first_pending = None
        self.last_completion = None
        self.pending_count = 0

    async def run(self) -> None:
        backoff_until = 0.0
        while True:
            try:
                if self.due() and self._clock() >= backoff_until:
                    await self.flush()
                    if self.first_pending is not None:
                        backoff_until = self._clock() + 60
            except asyncio.CancelledError:
                raise
            except Exception:  # pragma: no cover
                log.exception("scan loop error")
            await asyncio.sleep(5)

    def snapshot(self) -> dict[str, Any]:
        return {"pending": self.pending_count, "last_scan": self.last_scan}
