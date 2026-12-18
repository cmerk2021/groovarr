"""Environment configuration and the typed application settings model.

Environment variables only *seed* defaults on first run (and define the container
paths). After the first start the database is the source of truth for every
user-facing setting; see ``app.services.settings_store``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Env:
    """Process-level configuration that cannot change at runtime."""

    config_dir: Path = field(default_factory=lambda: Path(_env("GROOVARR_CONFIG_DIR", "/config")))
    music_dir: Path = field(default_factory=lambda: Path(_env("GROOVARR_MUSIC_DIR", "/music")))
    downloads_dir: Path = field(default_factory=lambda: Path(_env("GROOVARR_DOWNLOADS_DIR", "/downloads")))
    originals_dir: Path = field(
        default_factory=lambda: Path(_env("GROOVARR_ORIGINALS_DIR", "/music-originals"))
    )
    static_dir: Path = field(default_factory=lambda: Path(_env("GROOVARR_STATIC_DIR", "/app/static")))
    port: int = field(default_factory=lambda: int(_env("GROOVARR_PORT", "8484")))
    # "auto" -> Secure flag when the request came in over https (incl. X-Forwarded-Proto)
    cookie_secure: str = field(default_factory=lambda: _env("GROOVARR_COOKIE_SECURE", "auto"))
    # Use built-in mock clients for slskd/Spotify/Navidrome (demo + tests)
    mock_services: bool = field(default_factory=lambda: _env_bool("GROOVARR_MOCK_SERVICES", False))
    disable_workers: bool = field(default_factory=lambda: _env_bool("GROOVARR_DISABLE_WORKERS", False))

    @property
    def db_path(self) -> Path:
        return self.config_dir / "groovarr.db"

    @property
    def key_path(self) -> Path:
        return self.config_dir / "secret.key"

    @property
    def cache_dir(self) -> Path:
        return self.config_dir / "cache"

    @property
    def tmp_dir(self) -> Path:
        return self.config_dir / "tmp"

    @property
    def logs_dir(self) -> Path:
        return self.config_dir / "logs"

    @property
    def backups_dir(self) -> Path:
        return self.config_dir / "backups"


_env_singleton: Env | None = None


def get_env() -> Env:
    global _env_singleton
    if _env_singleton is None:
        _env_singleton = Env()
    return _env_singleton


def reset_env() -> None:
    """Testing hook: re-read the environment."""
    global _env_singleton
    _env_singleton = None


LibraryFormat = Literal["mp3_320", "mp3_v0", "aac_256", "opus_160", "flac", "keep", "custom"]
LyricsMode = Literal["both", "embed", "sidecar", "off"]

# Keys whose values are encrypted at rest and never returned by the API.
SECRET_KEYS: frozenset[str] = frozenset(
    {"slskd_api_key", "slskd_password", "navidrome_password", "spotify_client_secret"}
)


class AppSettings(BaseModel):
    """All runtime-editable settings. Stored in the ``settings`` table."""

    # --- slskd ---
    slskd_url: str = "http://slskd:5030"
    slskd_api_key: str = ""
    slskd_username: str = ""
    slskd_password: str = ""
    # Path slskd reports for its downloads dir; only set when it differs from /downloads
    slskd_download_path: str = ""
    slskd_share_scan: bool = False
    slskd_search_timeout: int = Field(default=20, ge=5, le=120)

    # --- Navidrome ---
    navidrome_url: str = "http://navidrome:4533"
    navidrome_username: str = ""
    navidrome_password: str = ""

    # --- Spotify ---
    spotify_client_id: str = ""
    spotify_client_secret: str = ""
    spotify_market: str = "US"

    # --- Library ---
    library_format: LibraryFormat = "keep"
    custom_ffmpeg_args: str = ""
    custom_extension: str = "mka"
    skip_if_matching: bool = True
    transcode_jobs: int = Field(default=2, ge=1, le=16)
    folder_pattern: str = "{albumartist}/{album}/{discfolder}/{track} {title}"
    playlist_pattern: str = "{artist} - {title}"
    replaygain_enabled: bool = True
    replaygain_target: float = Field(default=-14.0, ge=-30, le=-5)
    lyrics_mode: LyricsMode = "both"
    lyrics_word_sync: bool = True  # write word-synced lyrics as Enhanced LRC (.elrc) when available
    retag_existing: bool = False
    archive_originals: bool = False
    delete_originals: bool = True

    # --- Matching ---
    duration_tolerance: int = Field(default=5, ge=1, le=60)
    min_lossy_bitrate: int = Field(default=256, ge=64, le=320)
    auto_threshold: int = Field(default=80, ge=1, le=100)
    floor_threshold: int = Field(default=40, ge=0, le=100)
    max_attempts: int = Field(default=3, ge=1, le=10)
    spectral_check: bool = True
    spectral_cutoff_khz: float = Field(default=19.0, ge=12, le=22)

    # --- Rate limiting / concurrency ---
    max_concurrent_searches: int = Field(default=2, ge=1, le=10)
    search_min_gap: float = Field(default=2.0, ge=0, le=60)
    searches_per_hour: int = Field(default=200, ge=1, le=5000)
    search_burst: int = Field(default=10, ge=1, le=100)
    max_concurrent_downloads: int = Field(default=4, ge=1, le=50)
    search_cache_ttl: int = Field(default=600, ge=0, le=86400)
    download_stall_minutes: int = Field(default=20, ge=2, le=1440)

    # --- Resilience / scans ---
    min_free_gb: float = Field(default=5.0, ge=0)
    scan_debounce: int = Field(default=60, ge=5, le=3600)
    scan_max_wait: int = Field(default=600, ge=30, le=86400)

    # --- Discover (v2; off until the user opts in) ---
    discover_enabled: bool = False
    discover_refresh_hours: int = Field(default=24, ge=6, le=168)

    # --- Appearance / dashboard (v2; defaults keep the app working as before) ---
    appearance_theme: Literal["dark", "light", "system"] = "dark"
    appearance_reduce_effects: bool = False
    appearance_background: Literal["adaptive", "gradient", "solid"] = "adaptive"
    dashboard_show_discover: bool = True
    dashboard_discover_count: int = Field(default=12, ge=4, le=24)

    # --- Misc ---
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    setup_complete: bool = False

    def public_dict(self) -> dict[str, Any]:
        """Settings as returned by the API: secrets replaced with a presence flag."""
        data = self.model_dump()
        for key in SECRET_KEYS:
            data[key] = ""
            data[f"{key}_set"] = bool(getattr(self, key))
        return data


PRESETS: dict[str, dict[str, Any]] = {
    "balanced": {
        "max_concurrent_searches": 2,
        "search_min_gap": 2.0,
        "searches_per_hour": 200,
        "search_burst": 10,
        "max_concurrent_downloads": 4,
    },
    "conservative": {
        "max_concurrent_searches": 1,
        "search_min_gap": 6.0,
        "searches_per_hour": 60,
        "search_burst": 3,
        "max_concurrent_downloads": 2,
    },
}

# env var -> settings key; used once to seed the DB on first run.
ENV_SEED_MAP: dict[str, str] = {
    "SLSKD_URL": "slskd_url",
    "SLSKD_API_KEY": "slskd_api_key",
    "SLSKD_USERNAME": "slskd_username",
    "SLSKD_PASSWORD": "slskd_password",
    "SLSKD_DOWNLOAD_PATH": "slskd_download_path",
    "SLSKD_SHARE_SCAN": "slskd_share_scan",
    "NAVIDROME_URL": "navidrome_url",
    "NAVIDROME_USERNAME": "navidrome_username",
    "NAVIDROME_PASSWORD": "navidrome_password",
    "SPOTIFY_CLIENT_ID": "spotify_client_id",
    "SPOTIFY_CLIENT_SECRET": "spotify_client_secret",
    "SPOTIFY_MARKET": "spotify_market",
    "LIBRARY_FORMAT": "library_format",
    "REPLAYGAIN_TARGET": "replaygain_target",
    "FOLDER_PATTERN": "folder_pattern",
    "LYRICS_MODE": "lyrics_mode",
    "LYRICS_WORD_SYNC": "lyrics_word_sync",
    "MIN_FREE_GB": "min_free_gb",
    "LOG_LEVEL": "log_level",
}


def seed_from_env() -> dict[str, Any]:
    """Collect setting values provided through the environment (first run only)."""
    out: dict[str, Any] = {}
    fields = AppSettings.model_fields
    for env_name, key in ENV_SEED_MAP.items():
        raw = os.environ.get(env_name)
        if raw is None or raw == "":
            continue
        annotation = fields[key].annotation
        value: Any = raw
        if annotation is bool:
            value = raw.strip().lower() in {"1", "true", "yes", "on"}
        elif annotation is int:
            value = int(raw)
        elif annotation is float:
            value = float(raw)
        out[key] = value
    return out
