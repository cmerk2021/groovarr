"""lrc.red lyrics lookup (fallback source, politely throttled).

lrc.red addresses every recording by ISRC and serves ``/s/<ISRC>.lyricsfile.yaml`` (plain text, line and
word timings in one document). Without an ISRC we use ``/search.json`` and accept only a close match.
"""

from __future__ import annotations

import re
from typing import Any

import httpx

from app import __version__
from app.services.enhanced_lrc import lyricsfile_plain, lyricsfile_to_lrc, parse_lyricsfile, strip_word_tags
from app.services.errors import ServiceUnavailable
from app.services.lrclib import Lyrics
from app.services.ratelimit import Throttle
from app.utils.normalize import normalize, similarity

SERVICE = "lrc.red"
BASE = "https://lrc.red"
USER_AGENT = f"Groovarr/{__version__} (https://github.com/groovarr/groovarr)"
_ISRC = re.compile(r"^[A-Z]{2}[A-Z0-9]{3}\d{7}$")


def normalize_isrc(isrc: str | None) -> str | None:
    if not isrc:
        return None
    cleaned = isrc.replace("-", "").strip().upper()
    return cleaned if _ISRC.match(cleaned) else None


class LrcRedClient:
    def __init__(self, min_interval: float = 1.0) -> None:
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(20.0, connect=10.0), headers={"User-Agent": USER_AGENT}, follow_redirects=True
        )
        self._throttle = Throttle(min_interval)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> httpx.Response:
        await self._throttle.wait()
        try:
            r = await self._client.get(f"{BASE}{path}", params=params)
        except httpx.HTTPError as exc:
            raise ServiceUnavailable(SERVICE, f"cannot reach lrc.red: {exc.__class__.__name__}") from exc
        if r.status_code == 429:
            self._throttle.penalize(float(r.headers.get("Retry-After", "30") or 30))
            raise ServiceUnavailable(SERVICE, "rate limited", 429)
        if r.status_code >= 500:
            raise ServiceUnavailable(SERVICE, f"HTTP {r.status_code}", r.status_code)
        return r

    async def _by_isrc(self, isrc: str) -> Lyrics | None:
        r = await self._get(f"/s/{isrc}.lyricsfile.yaml")
        if r.status_code != 200:
            return None
        doc = parse_lyricsfile(r.text)
        if doc is None:
            return None
        enhanced, synced = lyricsfile_to_lrc(doc)
        plain = lyricsfile_plain(doc)
        if enhanced and not synced:
            synced = strip_word_tags(enhanced)
        if not (enhanced or synced or plain):
            return None
        return Lyrics(synced=synced, plain=plain, instrumental=False, enhanced=enhanced, source=SERVICE)

    async def _search(self, artist: str, title: str, duration_s: int) -> str | None:
        r = await self._get("/search.json", {"q": f"{artist} {title}"})
        if r.status_code != 200:
            return None
        try:
            hits = r.json().get("hits") or []
        except ValueError:
            return None
        best: tuple[float, str] | None = None
        for h in hits:
            isrc = normalize_isrc(h.get("isrc"))
            if not isrc or h.get("byModel"):
                continue
            if abs((h.get("duration") or 0) - duration_s) > 3:
                continue
            score = similarity(normalize(h.get("title")), normalize(title)) + similarity(
                normalize(h.get("artist")), normalize(artist)
            )
            if score >= 1.6 and (best is None or score > best[0]):
                best = (score, isrc)
        return best[1] if best else None

    async def lookup(
        self, artist: str, title: str, album: str, duration_s: int, isrc: str | None = None
    ) -> Lyrics | None:
        key = normalize_isrc(isrc)
        if key:
            found = await self._by_isrc(key)
            if found:
                return found
        key = await self._search(artist, title, duration_s)
        return await self._by_isrc(key) if key else None
