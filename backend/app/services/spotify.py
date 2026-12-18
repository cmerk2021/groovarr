"""Spotify Web API (client-credentials flow) with DB caching and polite rate limiting.

Only public catalog data is used: no user OAuth, so private playlists, Liked Songs,
and (for apps created after Nov 2024) Spotify-owned editorial playlists are not
reachable. The UI explains this when a playlist returns 404.
"""

from __future__ import annotations

import asyncio
import base64
import functools
import re
import time
from datetime import timedelta
from typing import Any, Protocol

import httpx
from sqlalchemy import delete

from app.core.logging import get_logger
from app.db.models import SpotifyCache, utcnow
from app.db.session import session_scope
from app.services.errors import AuthError, NotFound, ServiceError, ServiceUnavailable
from app.services.ratelimit import Throttle
from app.utils.normalize import normalize

log = get_logger("spotify")
SERVICE = "spotify"
API = "https://api.spotify.com/v1"
TOKEN_URL = "https://accounts.spotify.com/api/token"

_URL_RE = re.compile(
    r"open\.spotify\.com/(?:intl-[a-z-]+/)?(?:embed/)?(track|album|artist|playlist)/([A-Za-z0-9]{22})", re.I
)
_URI_RE = re.compile(r"spotify:(?:user:[^:]+:)?(track|album|artist|playlist):([A-Za-z0-9]{22})", re.I)


def parse_spotify_link(text: str) -> tuple[str, str] | None:
    """Return (kind, id) for a Spotify URL or URI, else None."""
    s = text.strip()
    m = _URL_RE.search(s) or _URI_RE.search(s)
    if not m:
        return None
    return m.group(1).lower(), m.group(2)


class SpotifyApi(Protocol):
    async def get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]: ...
    async def check(self) -> dict[str, Any]: ...
    async def aclose(self) -> None: ...


class SpotifyClient:
    def __init__(self, client_id: str, client_secret: str) -> None:
        self.client_id = client_id
        self.client_secret = client_secret
        self._token: str | None = None
        self._token_exp = 0.0
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=10.0))
        self._throttle = Throttle(0.12)
        self._token_lock = asyncio.Lock()

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _ensure_token(self) -> str:
        async with self._token_lock:
            if self._token and time.time() < self._token_exp - 60:
                return self._token
            if not (self.client_id and self.client_secret):
                raise AuthError(SERVICE, "Spotify Client ID/Secret are not configured")
            basic = base64.b64encode(f"{self.client_id}:{self.client_secret}".encode()).decode()
            try:
                r = await self._client.post(
                    TOKEN_URL,
                    data={"grant_type": "client_credentials"},
                    headers={"Authorization": f"Basic {basic}"},
                )
            except httpx.HTTPError as exc:
                raise ServiceUnavailable(SERVICE, f"cannot reach Spotify accounts service: {exc.__class__.__name__}") from exc
            if r.status_code in (400, 401):
                raise AuthError(SERVICE, "Spotify rejected the Client ID/Secret", r.status_code)
            if r.status_code >= 400:
                raise ServiceUnavailable(SERVICE, f"token request failed: HTTP {r.status_code}", r.status_code)
            data = r.json()
            self._token = data["access_token"]
            self._token_exp = time.time() + int(data.get("expires_in", 3600))
            return self._token

    async def get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        url = path if path.startswith("http") else f"{API}{path}"
        for attempt in range(4):
            token = await self._ensure_token()
            await self._throttle.wait()
            try:
                r = await self._client.get(url, params=params, headers={"Authorization": f"Bearer {token}"})
            except httpx.HTTPError as exc:
                if attempt < 2:
                    await asyncio.sleep(2 ** attempt)
                    continue
                raise ServiceUnavailable(SERVICE, f"cannot reach Spotify: {exc.__class__.__name__}") from exc
            if r.status_code == 429:
                retry_after = float(r.headers.get("Retry-After", "5") or 5)
                log.warning("spotify rate limited", extra={"retry_after": retry_after})
                self._throttle.penalize(retry_after)
                if retry_after > 120:
                    raise ServiceUnavailable(SERVICE, f"rate limited for {int(retry_after)}s", 429)
                continue
            if r.status_code == 401:
                self._token = None
                continue
            if r.status_code == 404:
                raise NotFound(SERVICE, "not found (it may be private or region-locked)", 404)
            if r.status_code == 403:
                raise ServiceError(SERVICE, "access denied by Spotify for this resource", 403)
            if r.status_code >= 500:
                if attempt < 2:
                    await asyncio.sleep(2 ** attempt)
                    continue
                raise ServiceUnavailable(SERVICE, f"HTTP {r.status_code}", r.status_code)
            if r.status_code >= 400:
                raise ServiceError(SERVICE, f"HTTP {r.status_code}", r.status_code)
            return r.json()
        raise ServiceUnavailable(SERVICE, "too many retries")

    async def check(self) -> dict[str, Any]:
        await self._ensure_token()
        await self.get("/search", {"q": "test", "type": "artist", "limit": 1})
        return {"ok": True}


# ---------------------------------------------------------------------------
# Normalization of Spotify objects into compact dicts used by API + workers
# ---------------------------------------------------------------------------

def _images(obj: dict[str, Any]) -> list[dict[str, Any]]:
    imgs = obj.get("images") or []
    return sorted(
        [{"url": i.get("url"), "width": i.get("width"), "height": i.get("height")} for i in imgs if i.get("url")],
        key=lambda i: (i.get("width") or 0),
        reverse=True,
    )


def best_image(obj: dict[str, Any] | None) -> str | None:
    if not obj:
        return None
    imgs = obj.get("images") or []
    if not imgs:
        return None
    return max(imgs, key=lambda i: (i.get("width") or 0) * (i.get("height") or 0) or 1).get("url")


def norm_artist_ref(a: dict[str, Any]) -> dict[str, Any]:
    return {"id": a.get("id"), "name": a.get("name") or ""}


def norm_album_simple(a: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": a.get("id"),
        "name": a.get("name") or "",
        "album_type": a.get("album_type") or "album",
        "album_group": a.get("album_group"),
        "release_date": a.get("release_date"),
        "total_tracks": a.get("total_tracks") or 0,
        "artists": [norm_artist_ref(x) for x in a.get("artists") or []],
        "images": _images(a),
        "image": best_image(a),
    }


def norm_track(t: dict[str, Any], album: dict[str, Any] | None = None) -> dict[str, Any]:
    alb = album or norm_album_simple(t.get("album") or {})
    return {
        "id": t.get("id"),
        "name": t.get("name") or "",
        "artists": [norm_artist_ref(x) for x in t.get("artists") or []],
        "album": alb,
        "duration_ms": t.get("duration_ms") or 0,
        "track_number": t.get("track_number") or 1,
        "disc_number": t.get("disc_number") or 1,
        "explicit": bool(t.get("explicit")),
        "isrc": (t.get("external_ids") or {}).get("isrc"),
        "is_playable": t.get("is_playable", True),
    }


def norm_artist(a: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": a.get("id"),
        "name": a.get("name") or "",
        "genres": a.get("genres") or [],
        "images": _images(a),
        "image": best_image(a),
        "followers": (a.get("followers") or {}).get("total"),
    }


_EDITION_RE = re.compile(
    r"\s*[\(\[][^\)\]]*(deluxe|remaster|edition|expanded|anniversary|explicit|clean|bonus|version|reissue)[^\)\]]*[\)\]]"
    r"|\s+-\s+[^-]*(deluxe|remaster|edition|expanded|anniversary|explicit|clean|reissue)[^-]*$",
    re.I,
)


def edition_key(album_name: str) -> str:
    """Key under which editions of the same release collapse."""
    return normalize(_EDITION_RE.sub("", album_name)) or normalize(album_name)


def edition_rank(album: dict[str, Any]) -> tuple[int, int, str]:
    """Lower sorts first = preferred edition: no edition keywords, not 'clean', earliest."""
    name = album.get("name") or ""
    lower = name.lower()
    noise = len(_EDITION_RE.findall(name))
    clean_penalty = 1 if re.search(r"\bclean\b", lower) else 0
    return (clean_penalty, noise, album.get("release_date") or "9999")


def album_category(album: dict[str, Any]) -> str:
    """album | ep | single | compilation | appears_on"""
    group = album.get("album_group") or album.get("album_type") or "album"
    if group == "appears_on":
        return "appears_on"
    if group == "compilation" or album.get("album_type") == "compilation":
        return "compilation"
    if group == "single" or album.get("album_type") == "single":
        return "ep" if (album.get("total_tracks") or 0) >= 4 else "single"
    return "album"


def collapse_editions(albums: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group albums into releases; each release lists its editions with the preferred first."""
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    order: list[tuple[str, str]] = []
    for a in albums:
        key = (album_category(a), edition_key(a.get("name") or ""))
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(a)
    out = []
    for key in order:
        eds = sorted(groups[key], key=edition_rank)
        preferred = eds[0]
        cat = key[0]
        out.append(
            {
                "key": f"{cat}:{key[1]}",
                "category": cat,
                "default_checked": cat in ("album", "ep"),
                "preferred": preferred,
                "editions": eds,
            }
        )
    out.sort(key=lambda r: r["preferred"].get("release_date") or "", reverse=True)
    return out


def _prioritized(fn):  # type: ignore[no-untyped-def]
    """Two-lane access to the Spotify rate budget.

    User-initiated calls (the default) run immediately and are counted. Calls made with
    ``background=True`` (the Discover task) wait until no user call is in flight, so they
    always sit below searches the user is waiting on. Both lanes share the client's throttle
    and its 429 handling.
    """

    @functools.wraps(fn)
    async def wrapper(self, *args, background: bool = False, **kwargs):  # type: ignore[no-untyped-def]
        if background:
            await self._wait_for_users()
            return await fn(self, *args, **kwargs)
        self._user_active += 1
        try:
            return await fn(self, *args, **kwargs)
        finally:
            self._user_active -= 1

    return wrapper


class SpotifyService:
    """Cached, normalized catalog access."""

    TTL = {
        "search": timedelta(hours=1),
        "track": timedelta(days=30),
        "album": timedelta(days=7),
        "artist": timedelta(days=7),
        "artist_albums": timedelta(hours=12),
        "playlist": timedelta(minutes=10),
    }

    def __init__(self, api: SpotifyApi, market: str = "US") -> None:
        self.api = api
        self.market = market or "US"
        self._user_active = 0  # user-initiated calls currently in flight

    async def _wait_for_users(self, poll: float = 0.25, max_wait: float = 120.0) -> None:
        waited = 0.0
        while self._user_active > 0 and waited < max_wait:
            await asyncio.sleep(poll)
            waited += poll

    # --- cache helpers -----------------------------------------------------
    def _cache_get(self, key: str) -> dict[str, Any] | None:
        with session_scope() as s:
            row = s.get(SpotifyCache, key)
            if row and row.expires_at > utcnow():
                return row.data
        return None

    def _cache_put(self, key: str, kind: str, data: dict[str, Any]) -> None:
        with session_scope() as s:
            row = s.get(SpotifyCache, key)
            exp = utcnow() + self.TTL[kind]
            if row:
                row.data = data
                row.fetched_at = utcnow()
                row.expires_at = exp
            else:
                s.add(SpotifyCache(key=key, data=data, expires_at=exp))

    @staticmethod
    def purge_expired() -> int:
        with session_scope() as s:
            res = s.execute(delete(SpotifyCache).where(SpotifyCache.expires_at < utcnow()))
            return res.rowcount or 0  # type: ignore[attr-defined]

    async def _paged(self, path: str, params: dict[str, Any], max_items: int = 10000) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        data = await self.api.get(path, params)
        while True:
            items.extend(data.get("items") or [])
            nxt = data.get("next")
            if not nxt or len(items) >= max_items:
                break
            data = await self.api.get(nxt)
        return items

    # --- catalog -----------------------------------------------------------
    @_prioritized
    async def search(self, q: str, types: str = "artist,album,track", limit: int = 10) -> dict[str, Any]:
        key = f"search:{types}:{limit}:{normalize(q)}"
        cached = self._cache_get(key)
        if cached:
            return cached
        data = await self.api.get("/search", {"q": q, "type": types, "limit": limit, "market": self.market})
        out = {
            "artists": [norm_artist(a) for a in (data.get("artists") or {}).get("items") or [] if a],
            "albums": [norm_album_simple(a) for a in (data.get("albums") or {}).get("items") or [] if a],
            "tracks": [norm_track(t) for t in (data.get("tracks") or {}).get("items") or [] if t],
        }
        self._cache_put(key, "search", out)
        return out

    @_prioritized
    async def track(self, track_id: str) -> dict[str, Any]:
        key = f"track:{track_id}"
        cached = self._cache_get(key)
        if cached:
            return cached
        data = await self.api.get(f"/tracks/{track_id}", {"market": self.market})
        out = norm_track(data)
        self._cache_put(key, "track", out)
        return out

    @_prioritized
    async def album(self, album_id: str) -> dict[str, Any]:
        key = f"album:{album_id}"
        cached = self._cache_get(key)
        if cached:
            return cached
        data = await self.api.get(f"/albums/{album_id}", {"market": self.market})
        simple = norm_album_simple(data)
        raw_tracks = list((data.get("tracks") or {}).get("items") or [])
        nxt = (data.get("tracks") or {}).get("next")
        while nxt:
            page = await self.api.get(nxt)
            raw_tracks.extend(page.get("items") or [])
            nxt = page.get("next")
        tracks = [norm_track(t, simple) for t in raw_tracks if t and t.get("id")]
        total_discs = max((t["disc_number"] for t in tracks), default=1)
        out = {
            **simple,
            "label": data.get("label"),
            "genres": data.get("genres") or [],
            "upc": (data.get("external_ids") or {}).get("upc"),
            "total_discs": total_discs,
            "tracks": tracks,
        }
        self._cache_put(key, "album", out)
        return out

    @_prioritized
    async def artist(self, artist_id: str) -> dict[str, Any]:
        key = f"artist:{artist_id}"
        cached = self._cache_get(key)
        if cached:
            return cached
        out = norm_artist(await self.api.get(f"/artists/{artist_id}"))
        self._cache_put(key, "artist", out)
        return out

    @_prioritized
    async def artist_albums(self, artist_id: str, use_cache: bool = True) -> list[dict[str, Any]]:
        key = f"artist_albums:{artist_id}"
        if use_cache:
            cached = self._cache_get(key)
            if cached:
                return cached["albums"]
        items = await self._paged(
            f"/artists/{artist_id}/albums",
            {"include_groups": "album,single,compilation,appears_on", "limit": 50, "market": self.market},
            max_items=1000,
        )
        albums = [norm_album_simple(a) for a in items if a and a.get("id")]
        self._cache_put(key, "artist_albums", {"albums": albums})
        return albums

    @_prioritized
    async def playlist(self, playlist_id: str) -> dict[str, Any]:
        key = f"playlist:{playlist_id}"
        cached = self._cache_get(key)
        if cached:
            return cached
        data = await self.api.get(
            f"/playlists/{playlist_id}",
            {"market": self.market, "fields": "id,name,description,owner(display_name),images,tracks(total)"},
        )
        try:
            raw = await self._paged(f"/playlists/{playlist_id}/tracks", {"market": self.market, "limit": 100})
        except NotFound:
            raw = await self._paged(f"/playlists/{playlist_id}/items", {"market": self.market, "limit": 100})
        tracks = []
        for entry in raw:
            t = (entry or {}).get("track") or (entry or {}).get("item")
            if not t or t.get("type", "track") != "track" or not t.get("id") or t.get("is_local"):
                continue
            tracks.append(norm_track(t))
        out = {
            "id": data.get("id") or playlist_id,
            "name": data.get("name") or "Playlist",
            "description": data.get("description") or "",
            "owner": (data.get("owner") or {}).get("display_name"),
            "images": _images(data),
            "image": best_image(data),
            "tracks": tracks,
        }
        self._cache_put(key, "playlist", out)
        return out

    async def album_totals(self, album_id: str) -> tuple[int, int]:
        """(total_tracks, total_discs) for an album."""
        alb = await self.album(album_id)
        return alb.get("total_tracks") or len(alb["tracks"]), alb.get("total_discs") or 1

    async def genres_for(self, artist_id: str | None) -> list[str]:
        if not artist_id:
            return []
        try:
            return (await self.artist(artist_id)).get("genres") or []
        except ServiceError:
            return []
