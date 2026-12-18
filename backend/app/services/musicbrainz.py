"""MusicBrainz client (artist lookup + release groups). Polite: <= 1 request/second and a real User-Agent."""

from __future__ import annotations

import asyncio
from typing import Any, Protocol

import httpx

from app import __version__
from app.core.logging import get_logger
from app.services.errors import ServiceError, ServiceUnavailable
from app.services.ratelimit import Throttle

log = get_logger("musicbrainz")
SERVICE = "musicbrainz"
BASE = "https://musicbrainz.org/ws/2"
REPO_URL = "https://github.com/cmerk2021/groovarr"
USER_AGENT = f"Groovarr/{__version__.rsplit('.', 1)[0]} (+{REPO_URL})"  # "Groovarr/2.0 (+<repo url>)"


class MusicBrainzApi(Protocol):
    async def search_artist(self, name: str) -> list[dict[str, Any]]: ...
    async def release_groups(self, mbid: str, limit: int = 5) -> list[dict[str, Any]]: ...
    async def aclose(self) -> None: ...


class MusicBrainzClient:
    def __init__(self, min_interval: float = 1.1) -> None:
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(20.0, connect=10.0),
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        )
        self._throttle = Throttle(min_interval)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        for attempt in range(3):
            await self._throttle.wait()
            try:
                r = await self._client.get(f"{BASE}{path}", params={**params, "fmt": "json"})
            except httpx.HTTPError as exc:
                raise ServiceUnavailable(SERVICE, f"cannot reach MusicBrainz: {exc.__class__.__name__}") from exc
            if r.status_code in (429, 503):
                wait = float(r.headers.get("Retry-After", "5") or 5)
                self._throttle.penalize(wait)
                if attempt == 2 or wait > 120:
                    raise ServiceUnavailable(SERVICE, f"rate limited (HTTP {r.status_code})", r.status_code)
                await asyncio.sleep(min(wait, 30))
                continue
            if r.status_code >= 400:
                raise ServiceError(SERVICE, f"HTTP {r.status_code}", r.status_code)
            return r.json()
        raise ServiceUnavailable(SERVICE, "too many retries")

    async def search_artist(self, name: str) -> list[dict[str, Any]]:
        escaped = name.replace("\\", "\\\\").replace('"', '\\"')
        data = await self._get("/artist", {"query": f'artist:"{escaped}"', "limit": 5})
        return [
            {"mbid": a["id"], "name": a.get("name") or "", "score": int(a.get("score") or 0)}
            for a in data.get("artists") or [] if a.get("id")
        ]

    async def release_groups(self, mbid: str, limit: int = 5) -> list[dict[str, Any]]:
        data = await self._get("/release-group", {"artist": mbid, "type": "album", "limit": 100})
        groups = [
            g for g in data.get("release-groups") or []
            if g.get("id") and not g.get("secondary-types") and (g.get("primary-type") or "Album") == "Album"
        ]
        groups.sort(key=lambda g: g.get("first-release-date") or "9999")
        return [{"mbid": g["id"], "title": g.get("title") or "", "date": g.get("first-release-date") or ""}
                for g in groups[:limit]]
