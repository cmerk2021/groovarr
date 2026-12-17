"""lrclib.net lyrics lookup (politely throttled).

lrclib's ``syncedLyrics`` is line-level LRC only; word-level timings live in the ``lyricsfile`` YAML
(``hasWordSync``), which is converted to Enhanced LRC here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from app import __version__
from app.services.enhanced_lrc import lyricsfile_to_lrc, parse_lyricsfile, strip_word_tags
from app.services.errors import ServiceUnavailable
from app.services.ratelimit import Throttle
from app.utils.normalize import normalize, similarity

SERVICE = "lrclib"
BASE = "https://lrclib.net/api"
USER_AGENT = f"Groovarr/{__version__} (https://github.com/groovarr/groovarr)"


@dataclass
class Lyrics:
    synced: str | None
    plain: str | None
    instrumental: bool = False
    enhanced: str | None = None  # Enhanced LRC (word-level timings)
    source: str = ""

    @property
    def status(self) -> str:
        if self.enhanced:
            return "enhanced"
        if self.synced:
            return "synced"
        if self.plain:
            return "plain"
        if self.instrumental:
            return "instrumental"
        return "missing"


class LyricsApi(Protocol):
    async def lookup(
        self, artist: str, title: str, album: str, duration_s: int, isrc: str | None = None
    ) -> Lyrics | None: ...
    async def aclose(self) -> None: ...


def _to_lyrics(d: dict[str, Any]) -> Lyrics:
    synced = d.get("syncedLyrics") or None
    enhanced = None
    if d.get("hasWordSync"):
        doc = parse_lyricsfile(d.get("lyricsfile"))
        if doc is not None:
            enhanced, doc_synced = lyricsfile_to_lrc(doc)
            synced = synced or doc_synced
    if enhanced and not synced:
        synced = strip_word_tags(enhanced)
    return Lyrics(
        synced=synced,
        plain=(d.get("plainLyrics") or None),
        instrumental=bool(d.get("instrumental")),
        enhanced=enhanced,
        source=SERVICE,
    )


class LrclibClient:
    def __init__(self, min_interval: float = 1.0) -> None:
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=10.0), headers={"User-Agent": USER_AGENT})
        self._throttle = Throttle(min_interval)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _get(self, path: str, params: dict[str, Any]) -> httpx.Response:
        await self._throttle.wait()
        try:
            r = await self._client.get(f"{BASE}{path}", params=params)
        except httpx.HTTPError as exc:
            raise ServiceUnavailable(SERVICE, f"cannot reach lrclib: {exc.__class__.__name__}") from exc
        if r.status_code == 429:
            self._throttle.penalize(float(r.headers.get("Retry-After", "30") or 30))
            raise ServiceUnavailable(SERVICE, "rate limited", 429)
        if r.status_code >= 500:
            raise ServiceUnavailable(SERVICE, f"HTTP {r.status_code}", r.status_code)
        return r

    async def lookup(
        self, artist: str, title: str, album: str, duration_s: int, isrc: str | None = None
    ) -> Lyrics | None:
        found: Lyrics | None = None
        r = await self._get(
            "/get",
            {"artist_name": artist, "track_name": title, "album_name": album, "duration": duration_s},
        )
        if r.status_code == 200:
            found = _to_lyrics(r.json())
            if found.enhanced or found.instrumental:
                return found
        # The exact record has no word timings (or there is no exact record): look through close matches,
        # since another release of the same recording may be word-synced.
        r = await self._get("/search", {"artist_name": artist, "track_name": title})
        if r.status_code != 200:
            return found
        best: tuple[float, dict[str, Any]] | None = None
        for cand in r.json() or []:
            if abs((cand.get("duration") or 0) - duration_s) > 3:
                continue
            score = similarity(normalize(cand.get("trackName")), normalize(title)) + similarity(
                normalize(cand.get("artistName")), normalize(artist)
            )
            if score < 1.6:
                continue
            if cand.get("hasWordSync"):
                score += 0.5
            elif cand.get("syncedLyrics"):
                score += 0.2
            if best is None or score > best[0]:
                best = (score, cand)
        if best is None:
            return found
        cand = _to_lyrics(best[1])
        if found is None:
            return cand
        if cand.enhanced:
            # keep the exact match's own line-synced/plain text, add the word timings
            return Lyrics(found.synced or cand.synced, found.plain or cand.plain, False, cand.enhanced, SERVICE)
        return found
