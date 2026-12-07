"""Per-service health tracking with exponential backoff and a disk-space guard."""

from __future__ import annotations

import asyncio
import shutil
import time
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from app.core.events import bus
from app.core.logging import get_logger
from app.services.errors import AuthError, ServiceError, ServiceUnavailable
from app.services.ratelimit import backoff_delay

if TYPE_CHECKING:
    from app.core.context import AppContext

log = get_logger("health")

SERVICES = ("slskd", "navidrome", "spotify")
UP_INTERVAL = 60.0


@dataclass
class ServiceHealth:
    name: str
    status: str = "unknown"  # up | down | error | unconfigured | unknown
    message: str = ""
    failures: int = 0
    last_check: float | None = None
    last_ok: float | None = None
    next_check: float = 0.0
    details: dict[str, Any] = field(default_factory=dict)

    def public(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("next_check")
        d["retry_in"] = max(0, round(self.next_check - time.monotonic())) if self.status != "up" else None
        return d


@dataclass
class DiskStatus:
    path: str
    free_gb: float | None
    total_gb: float | None
    low: bool


class HealthMonitor:
    def __init__(self, ctx: AppContext) -> None:
        self.ctx = ctx
        self.services: dict[str, ServiceHealth] = {n: ServiceHealth(n) for n in SERVICES}
        self.disks: list[DiskStatus] = []
        self.disk_low = False
        self._task: asyncio.Task[None] | None = None
        self._last_disk = 0.0

    def is_up(self, name: str) -> bool:
        return self.services[name].status == "up"

    def _set(self, name: str, status: str, message: str = "", details: dict[str, Any] | None = None) -> None:
        h = self.services[name]
        now = time.monotonic()
        changed = h.status != status or h.message != message
        h.last_check = time.time()
        if status == "up":
            h.failures = 0
            h.last_ok = time.time()
            h.next_check = now + UP_INTERVAL
        else:
            h.next_check = now + backoff_delay(h.failures, base=5.0, cap=300.0)
            h.failures += 1
        prev = h.status
        h.status = status
        h.message = message
        if details is not None:
            h.details = details
        if changed:
            level = log.info if status == "up" else log.warning
            level("service %s: %s -> %s %s", name, prev, status, message)
            bus.publish("health", self.snapshot())
            if status == "up" and prev != "up":
                self.ctx.wake_workers()

    def report_failure(self, name: str, exc: Exception) -> None:
        """Workers call this when a request failed because the service is unavailable."""
        if self.services[name].status == "up" or self.services[name].status == "unknown":
            self.services[name].failures = 0
        msg = exc.message if isinstance(exc, ServiceError) else str(exc)
        self._set(name, "error" if isinstance(exc, AuthError) else "down", msg)

    def report_ok(self, name: str) -> None:
        if self.services[name].status != "up":
            self._set(name, "up", "")

    def _configured(self, name: str) -> bool:
        s = self.ctx.settings.current
        if self.ctx.env.mock_services:
            return True
        if name == "slskd":
            return bool(s.slskd_url and (s.slskd_api_key or (s.slskd_username and s.slskd_password)))
        if name == "navidrome":
            return bool(s.navidrome_url and s.navidrome_username and s.navidrome_password)
        return bool(s.spotify_client_id and s.spotify_client_secret)

    async def check(self, name: str) -> None:
        if not self._configured(name):
            self._set(name, "unconfigured", "not configured yet")
            self.services[name].next_check = time.monotonic() + 30
            return
        client = {"slskd": self.ctx.slskd, "navidrome": self.ctx.navidrome, "spotify": self.ctx.spotify_api}[name]
        try:
            details = await asyncio.wait_for(client.check(), timeout=30)
            self._set(name, "up", "", details)
        except AuthError as exc:
            self._set(name, "error", exc.message)
        except (ServiceUnavailable, TimeoutError) as exc:
            self._set(name, "down", exc.message if isinstance(exc, ServiceError) else "timed out")
        except ServiceError as exc:
            self._set(name, "error", exc.message)
        except Exception as exc:  # noqa: BLE001
            self._set(name, "down", f"{exc.__class__.__name__}: {exc}")

    def force_recheck(self) -> None:
        for h in self.services.values():
            h.next_check = 0.0

    def check_disks(self) -> None:
        env = self.ctx.env
        threshold = self.ctx.settings.current.min_free_gb
        disks = []
        for p in (env.music_dir, env.downloads_dir):
            try:
                usage = shutil.disk_usage(p)
                free = usage.free / 1e9
                disks.append(DiskStatus(str(p), round(free, 2), round(usage.total / 1e9, 2), free < threshold))
            except OSError:
                disks.append(DiskStatus(str(p), None, None, False))
        low = any(d.low for d in disks)
        changed = low != self.disk_low or not self.disks
        self.disks = disks
        self.disk_low = low
        if changed:
            if low:
                log.warning("free disk space below %.1f GB; new downloads paused", threshold)
            bus.publish("health", self.snapshot())
            if not low:
                self.ctx.wake_workers()

    def snapshot(self) -> dict[str, Any]:
        return {
            "services": {n: h.public() for n, h in self.services.items()},
            "disk": {"low": self.disk_low, "threshold_gb": self.ctx.settings.current.min_free_gb,
                     "paths": [asdict(d) for d in self.disks]},
            "mock": self.ctx.env.mock_services,
        }

    async def run(self) -> None:
        while True:
            try:
                now = time.monotonic()
                for name, h in self.services.items():
                    if now >= h.next_check:
                        await self.check(name)
                if now - self._last_disk > 30:
                    self._last_disk = now
                    self.check_disks()
            except asyncio.CancelledError:
                raise
            except Exception:  # pragma: no cover
                log.exception("health loop error")
            await asyncio.sleep(2)
