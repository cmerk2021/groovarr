"""ListenBrainz public (no account, no key) endpoints: similar artists and top release groups."""

from __future__ import annotations

from typing import Any, Protocol

import httpx

from app.core.logging import get_logger
from app.services.errors import ServiceError, ServiceUnavailable
from app.services.musicbrainz import USER_AGENT
from app.services.ratelimit import Throttle

log = get_logger("listenbrainz")
SERVICE = "listenbrainz"
LABS = "https://labs.api.listenbrainz.org"
API = "https://api.listenbrainz.org/1"
SIMILAR_ALGORITHM = "session_based_days_9000_session_300_contribution_5_threshold_15_limit_50_skip_30"


class ListenBrainzApi(Protocol):
    async def similar_artists(self, mbid: str, limit: int = 20) -> list[dict[str, Any]]: ...
    async def top_release_groups(self, mbid: str, limit: int = 3) -> list[dict[str, Any]]: ...
    async def aclose(self) -> None: ...


class ListenBrainzClient:
    def __init__(self, min_interval: float = 1.0) -> None:
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(30.0, connect=10.0), headers={"User-Agent": USER_AGENT, "Accept": "application/json"}
        )
        self._throttle = Throttle(min_interval)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _get(self, url: str, params: dict[str, Any] | None = None) -> Any:
        await self._throttle.wait()
        try:
            r = await self._client.get(url, params=params)
        except httpx.HTTPError as exc:
            raise ServiceUnavailable(SERVICE, f"cannot reach ListenBrainz: {exc.__class__.__name__}") from exc
        if r.status_code == 429:
            wait = float(r.headers.get("Retry-After", "10") or 10)
            self._throttle.penalize(wait)
            raise ServiceUnavailable(SERVICE, "rate limited", 429)
        if r.status_code == 404 or r.status_code == 204:
            return []
        if r.status_code >= 500:
            raise ServiceUnavailable(SERVICE, f"HTTP {r.status_code}", r.status_code)
        if r.status_code >= 400:
            raise ServiceError(SERVICE, f"HTTP {r.status_code}", r.status_code)
        try:
            return r.json()
        except ValueError:
            return []

    async def similar_artists(self, mbid: str, limit: int = 20) -> list[dict[str, Any]]:
        data = await self._get(f"{LABS}/similar-artists/json",
                               {"artist_mbids": mbid, "algorithm": SIMILAR_ALGORITHM})
        rows = data if isinstance(data, list) else []
        out = [
            {"mbid": r.get("artist_mbid"), "name": r.get("name") or "", "score": float(r.get("score") or 0)}
            for r in rows if r.get("artist_mbid") and r.get("name")
        ]
        out.sort(key=lambda r: r["score"], reverse=True)
        return out[:limit]

    async def top_release_groups(self, mbid: str, limit: int = 3) -> list[dict[str, Any]]:
        data = await self._get(f"{API}/popularity/top-release-groups-for-artist/{mbid}")
        rows = data if isinstance(data, list) else []
        return [
            {"mbid": r.get("release_group_mbid"), "title": r.get("release_group_name") or "",
             "listens": int(r.get("total_listen_count") or 0)}
            for r in rows if r.get("release_group_name")
        ][:limit]
