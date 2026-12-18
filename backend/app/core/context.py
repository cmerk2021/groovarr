"""Application context: settings, clients, limiters and workers wired together."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

import httpx

from app.core.config import AppSettings, Env
from app.core.logging import get_logger, set_level
from app.core.security import SecretBox
from app.services.health import HealthMonitor
from app.services.listenbrainz import ListenBrainzApi, ListenBrainzClient
from app.services.lrclib import LyricsApi
from app.services.lyrics import LyricsService
from app.services.musicbrainz import MusicBrainzApi, MusicBrainzClient
from app.services.navidrome import NavidromeApi, NavidromeClient
from app.services.ratelimit import SearchLimiter
from app.services.settings_store import SettingsStore
from app.services.slskd import SlskdApi, SlskdClient
from app.services.spotify import SpotifyApi, SpotifyClient, SpotifyService

if TYPE_CHECKING:
    from app.tasks.scheduler import Scheduler
    from app.workers.engine import QueueEngine
    from app.workers.scans import ScanDebouncer

log = get_logger("context")

CONNECTION_KEYS = {
    "slskd": ("slskd_url", "slskd_api_key", "slskd_username", "slskd_password"),
    "navidrome": ("navidrome_url", "navidrome_username", "navidrome_password"),
    "spotify": ("spotify_client_id", "spotify_client_secret"),
}


def make_client(service: str, s: AppSettings, env: Env, mock: Any = None) -> Any:
    if env.mock_services and mock is not None:
        return mock
    if service == "slskd":
        return SlskdClient(s.slskd_url, s.slskd_api_key, s.slskd_username, s.slskd_password)
    if service == "navidrome":
        return NavidromeClient(s.navidrome_url, s.navidrome_username, s.navidrome_password)
    if service == "spotify":
        return SpotifyClient(s.spotify_client_id, s.spotify_client_secret)
    raise ValueError(service)


class AppContext:
    def __init__(self, env: Env, box: SecretBox, settings: SettingsStore) -> None:
        self.env = env
        self.box = box
        self.settings = settings
        s = settings.current
        self.limiter = SearchLimiter(s.max_concurrent_searches, s.search_min_gap, s.searches_per_hour, s.search_burst)
        self.health = HealthMonitor(self)
        self.http = httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0), follow_redirects=True)
        self._mocks: dict[str, Any] = {}
        if env.mock_services:
            from app.services.mock.clients import (
                MockListenBrainz,
                MockLrclib,
                MockMusicBrainz,
                MockNavidrome,
                MockSlskd,
                MockSpotifyApi,
            )

            self._mocks = {
                "slskd": MockSlskd(env.downloads_dir),
                "navidrome": MockNavidrome(),
                "spotify": MockSpotifyApi(),
                "lrclib": MockLrclib(),
                "listenbrainz": MockListenBrainz(),
                "musicbrainz": MockMusicBrainz(),
            }
        self.slskd: SlskdApi = make_client("slskd", s, env, self._mocks.get("slskd"))
        self.navidrome: NavidromeApi = make_client("navidrome", s, env, self._mocks.get("navidrome"))
        self.spotify_api: SpotifyApi = make_client("spotify", s, env, self._mocks.get("spotify"))
        self.spotify = SpotifyService(self.spotify_api, s.spotify_market)
        self.lyrics: LyricsApi = self._mocks.get("lrclib") or LyricsService(
            word_sync=lambda: self.settings.current.lyrics_word_sync
        )
        # Discover (v2): only touched by the daily "Discover refresh" task
        self.listenbrainz: ListenBrainzApi = self._mocks.get("listenbrainz") or ListenBrainzClient()
        self.musicbrainz: MusicBrainzApi = self._mocks.get("musicbrainz") or MusicBrainzClient()
        self.upgrade_error: str | None = None  # set when the v2 database upgrade failed and was rolled back
        self.dashboard: Any = None
        self.engine: QueueEngine | None = None
        self.scheduler: Scheduler | None = None
        self.scans: ScanDebouncer | None = None
        self._bg: set[asyncio.Task[Any]] = set()
        settings.on_change(self._on_settings_change)

    @property
    def mocks(self) -> dict[str, Any]:
        return self._mocks

    def spawn(self, coro: Any, name: str | None = None) -> asyncio.Task[Any]:
        task = asyncio.get_event_loop().create_task(coro, name=name)
        self._bg.add(task)
        task.add_done_callback(self._bg.discard)
        return task

    def wake_workers(self) -> None:
        if self.engine is not None:
            self.engine.wake()

    def _on_settings_change(self, old: AppSettings, new: AppSettings) -> None:
        self.limiter.reconfigure(
            new.max_concurrent_searches, new.search_min_gap, new.searches_per_hour, new.search_burst
        )
        if old.log_level != new.log_level:
            set_level(new.log_level)
        self.spotify.market = new.spotify_market or "US"
        for service, keys in CONNECTION_KEYS.items():
            if any(getattr(old, k) != getattr(new, k) for k in keys):
                self._replace_client(service, new)
        self._sync_discover(old, new)
        if old.min_free_gb != new.min_free_gb:
            self.health.check_disks()
        self.wake_workers()

    def _sync_discover(self, old: AppSettings, new: AppSettings) -> None:
        """Keep the Discover task in step with its settings.

        Runs as a background task so it executes after the settings transaction has committed
        (SQLite allows one writer; touching the tasks table inside it would block).
        """
        if self.scheduler is None:
            return
        interval = new.discover_refresh_hours * 3600 if old.discover_refresh_hours != new.discover_refresh_hours else None
        kick = new.discover_enabled and not old.discover_enabled and self.upgrade_error is None
        if interval is None and not kick:
            return

        async def apply() -> None:
            try:
                if interval is not None:
                    self.scheduler.update("discover_refresh", None, interval)  # type: ignore[union-attr]
                if kick:
                    self.scheduler.trigger("discover_refresh")  # type: ignore[union-attr]
            except Exception:  # noqa: BLE001  # pragma: no cover
                log.exception("could not sync the Discover task with settings")

        try:
            self.spawn(apply())
        except RuntimeError:  # no running loop (tests)
            pass

    def _replace_client(self, service: str, s: AppSettings) -> None:
        if self.env.mock_services:
            return
        old = getattr(self, "spotify_api" if service == "spotify" else service)
        new = make_client(service, s, self.env)
        if service == "spotify":
            self.spotify_api = new
            self.spotify.api = new
        else:
            setattr(self, service, new)
        try:
            self.spawn(old.aclose())
        except RuntimeError:  # no running loop (tests)
            pass
        self.health.services[service].next_check = 0.0
        log.info("%s connection settings changed; client rebuilt", service)

    def test_client(self, service: str, overrides: dict[str, Any]) -> Any:
        """A throwaway client built from current settings plus unsaved overrides (for Test buttons)."""
        data = self.settings.current.model_dump()
        for k, v in overrides.items():
            if k in data and v not in (None, ""):
                data[k] = v
        return make_client(service, AppSettings(**data), self.env, self._mocks.get(service))

    async def aclose(self) -> None:
        for task in list(self._bg):
            task.cancel()
        for c in (self.slskd, self.navidrome, self.spotify_api, self.lyrics, self.listenbrainz, self.musicbrainz):
            try:
                await c.aclose()
            except Exception:  # noqa: BLE001
                pass
        await self.http.aclose()


_ctx: AppContext | None = None


def set_ctx(ctx: AppContext | None) -> None:
    global _ctx
    _ctx = ctx


def get_ctx() -> AppContext:
    if _ctx is None:
        raise RuntimeError("application context not initialised")
    return _ctx
