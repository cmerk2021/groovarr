"""Dashboard aggregation.

``build`` only reads the database and in-memory caches, so ``GET /api/dashboard`` never waits on
an external service. Navidrome/slskd numbers (and the disk-usage total) are refreshed by a
background loop; when a refresh fails the last known value is kept and flagged ``stale``.
"""

from __future__ import annotations

import asyncio
import os
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import func, select

from app import __version__
from app.core.logging import get_logger
from app.core.state_machine import ACTIVE_STATES, ItemState, LibraryStatus
from app.db.models import Download, Item, LibraryTrack, utcnow
from app.db.session import session_scope
from app.services import discover
from app.services.errors import ServiceError
from app.utils.paths import PathTraversalError, safe_join

if TYPE_CHECKING:
    from app.core.context import AppContext

log = get_logger("dashboard")

EXTERNAL_INTERVAL = 45.0  # seconds between refreshes of the Navidrome/slskd numbers
DISK_INTERVAL = 900.0  # the disk-usage total walks the library, so it refreshes rarely
STALE_AFTER = 3 * EXTERNAL_INTERVAL
PAYLOAD_TTL = 2.0
ATTENTION_LIMIT = 8
LIVE_LIMIT = 12
S = ItemState


@dataclass
class External:
    """Last known value of an external service's numbers."""

    value: dict[str, Any] | None = None
    updated_at: float | None = None  # epoch seconds of the last successful refresh
    error: str | None = None

    def ok(self, value: dict[str, Any], now: float) -> None:
        self.value, self.updated_at, self.error = value, now, None

    def fail(self, message: str) -> None:
        self.error = message  # keep the last value

    def view(self, keys: tuple[str, ...], now: float, stale_after: float = STALE_AFTER) -> dict[str, Any]:
        stale = self.error is not None or (self.updated_at is not None and now - self.updated_at > stale_after)
        out: dict[str, Any] = {k: (self.value or {}).get(k) for k in keys}
        out["stale"] = stale
        out["updated_at"] = datetime.fromtimestamp(self.updated_at, UTC).isoformat().replace("+00:00", "Z") \
            if self.updated_at else None
        return out


NAVIDROME_KEYS = ("total_songs", "last_scan", "scanning")
SLSKD_KEYS = ("transfer_speed_bps", "share_status", "active_transfers")


def _today_start_utc() -> datetime:
    local = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    return local.astimezone(UTC).replace(tzinfo=None)


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() + "Z" if dt else None


class DashboardService:
    def __init__(self, ctx: AppContext) -> None:
        self.ctx = ctx
        self.navidrome = External()
        self.slskd = External()
        self.disk_bytes: int | None = None
        self._cached: tuple[float, dict[str, Any]] | None = None

    # ------------------------------------------------------------- background refresh
    async def refresh_external(self) -> None:
        now = time.time()
        for name, ext in (("navidrome", self.navidrome), ("slskd", self.slskd)):
            client = getattr(self.ctx, name)
            try:
                if not self.ctx.health.is_up(name):
                    ext.fail(f"{name} is not reachable")
                    continue
                ext.ok(await asyncio.wait_for(client.stats(), timeout=10), now)
            except (ServiceError, TimeoutError, AttributeError) as exc:
                ext.fail(exc.message if isinstance(exc, ServiceError) else "timed out")
            except Exception as exc:  # noqa: BLE001
                ext.fail(f"{exc.__class__.__name__}")
        self._cached = None

    async def refresh_disk(self) -> None:
        music = self.ctx.env.music_dir
        with session_scope() as db:
            paths = db.scalars(
                select(LibraryTrack.path).where(LibraryTrack.status == LibraryStatus.PRESENT.value)
            ).all()

        def total() -> int:
            size = 0
            for rel in paths:
                try:
                    size += os.stat(safe_join(music, rel)).st_size
                except (OSError, PathTraversalError):
                    continue
            return size

        self.disk_bytes = await asyncio.to_thread(total)
        self._cached = None

    async def run(self) -> None:
        last_disk = 0.0
        await asyncio.sleep(3)
        while True:
            try:
                await self.refresh_external()
                if time.monotonic() - last_disk > DISK_INTERVAL or self.disk_bytes is None:
                    last_disk = time.monotonic()
                    await self.refresh_disk()
            except asyncio.CancelledError:
                raise
            except Exception:  # pragma: no cover
                log.exception("dashboard refresh failed")
            await asyncio.sleep(EXTERNAL_INTERVAL)

    # ------------------------------------------------------------------- payload
    def get(self) -> dict[str, Any]:
        now = time.monotonic()
        if self._cached and now - self._cached[0] < PAYLOAD_TTL:
            return self._cached[1]
        payload = self.build()
        self._cached = (now, payload)
        return payload

    def build(self) -> dict[str, Any]:
        ctx = self.ctx
        s = ctx.settings.current
        now = time.time()
        with session_scope() as db:
            counts = dict(db.execute(select(Item.state, func.count()).group_by(Item.state)).all())
            present = LibraryStatus.PRESENT.value
            tracks, albums, artists = db.execute(
                select(
                    func.count(),
                    func.count(func.distinct(func.coalesce(LibraryTrack.spotify_album_id, LibraryTrack.album))),
                    func.count(func.distinct(func.lower(LibraryTrack.album_artist))),
                ).where(LibraryTrack.status == present)
            ).one()
            downloads_today = db.scalar(
                select(func.count()).select_from(Download)
                .where(Download.state.in_(["done", "cleaned"]), Download.finished_at >= _today_start_utc())
            ) or 0

            live_rows = db.scalars(
                select(Item).where(Item.state.in_([S.DOWNLOADING.value, S.PROCESSING.value, S.SEARCHING.value,
                                                   S.MATCHING.value]))
                .order_by(Item.updated_at.desc()).limit(LIVE_LIMIT)
            ).all()
            live = [
                {"id": i.id, "title": i.title, "artists": i.artists or [], "album": i.album, "state": i.state,
                 "progress": round(min(max((i.progress or 0.0) / 100.0, 0.0), 1.0), 3), "image_url": i.image_url}
                for i in live_rows
            ]

            attention: list[dict[str, Any]] = []
            attention_counts: dict[str, int] = {}
            for kind, state in (("awaiting_approval", S.AWAITING_APPROVAL), ("failed", S.FAILED),
                                ("unavailable", S.UNAVAILABLE)):
                attention_counts[kind] = counts.get(state.value, 0)
                for i in db.scalars(select(Item).where(Item.state == state.value)
                                    .order_by(Item.updated_at.desc()).limit(ATTENTION_LIMIT)):
                    attention.append({
                        "kind": kind, "id": i.id, "title": i.title, "subtitle": ", ".join(i.artists or []),
                        "image_url": i.image_url, "state": i.state, "error": i.error, "request_id": i.request_id,
                    })
            missing_total = db.scalar(
                select(func.count()).select_from(LibraryTrack).where(LibraryTrack.status == LibraryStatus.MISSING.value)
            ) or 0
            attention_counts["missing"] = missing_total
            for lt in db.scalars(select(LibraryTrack).where(LibraryTrack.status == LibraryStatus.MISSING.value)
                                 .order_by(LibraryTrack.missing_since.desc()).limit(ATTENTION_LIMIT)):
                attention.append({
                    "kind": "missing", "id": lt.id, "title": lt.title, "subtitle": lt.artist, "image_url": None,
                    "state": "missing", "error": None, "request_id": None,
                })

            disc: dict[str, Any] = {"show": s.dashboard_show_discover, "items": []}
            if ctx.upgrade_error is not None:
                disc.update(enabled=False, building=False, progress=None)
            else:
                running = bool(ctx.scheduler and "discover_refresh" in ctx.scheduler.running)
                disc.update(discover.status(db, enabled=s.discover_enabled, running=running))
                if s.discover_enabled and s.dashboard_show_discover:
                    recs, _ = discover.visible_recommendations(db, limit=s.dashboard_discover_count)
                    disc["items"] = [discover.rec_dict(r) for r in recs]
            disc = {k: disc[k] for k in ("enabled", "building", "progress", "show", "items")}

        active = sum(counts.get(st.value, 0) for st in ACTIVE_STATES)
        return {
            "generated_at": _iso(utcnow()),
            "version": __version__,
            "library": {"tracks": tracks, "albums": albums, "artists": artists, "disk_bytes": self.disk_bytes},
            "queue": {"counts": counts, "active": active,
                      "pending_approvals": counts.get(S.AWAITING_APPROVAL.value, 0)},
            "downloads_today": downloads_today,
            "health": ctx.health.snapshot(),
            "navidrome": self.navidrome.view(NAVIDROME_KEYS, now),
            "slskd": self.slskd.view(SLSKD_KEYS, now),
            "live": live,
            "attention": attention,
            "attention_counts": attention_counts,
            "discover": disc,
        }
