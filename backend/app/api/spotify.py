"""Spotify catalog browsing with library/queue status annotations."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select

from app.api.deps import require_user
from app.core.context import get_ctx
from app.core.state_machine import LibraryStatus
from app.db.models import Item, LibraryTrack, MonitoredArtist
from app.db.session import session_scope
from app.services.errors import AuthError, NotFound, ServiceError, ServiceUnavailable
from app.services.spotify import collapse_editions, parse_spotify_link

router = APIRouter(prefix="/spotify", tags=["spotify"], dependencies=[Depends(require_user)])

PLAYLIST_404 = (
    "Spotify returned 'not found' for this playlist. Groovarr can only read public playlists: private "
    "playlists, Liked Songs, and Spotify-made editorial/algorithmic playlists (e.g. 'Discover Weekly', "
    "'Today's Top Hits') are not available to apps using client credentials. Make the playlist public or "
    "copy its tracks into a public playlist of your own."
)


def _http_error(exc: ServiceError, not_found: str | None = None) -> HTTPException:
    if isinstance(exc, NotFound):
        return HTTPException(status.HTTP_404_NOT_FOUND, not_found or "Not found on Spotify")
    if isinstance(exc, AuthError):
        return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                             f"Spotify credentials problem: {exc.message}. Check Settings → Connections.")
    if isinstance(exc, ServiceUnavailable):
        get_ctx().health.report_failure("spotify", exc)
        return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, f"Spotify is unavailable: {exc.message}")
    return HTTPException(status.HTTP_502_BAD_GATEWAY, f"Spotify error: {exc.message}")


def annotate(tracks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Add {status: {in_library, path, item_id, state}} to each normalized track."""
    ids = [t["id"] for t in tracks if t.get("id")]
    if not ids:
        return tracks
    with session_scope() as db:
        libs = {lt.spotify_track_id: lt for lt in db.scalars(select(LibraryTrack).where(LibraryTrack.spotify_track_id.in_(ids)))}
        items: dict[str, Item] = {}
        for it in db.scalars(select(Item).where(Item.spotify_track_id.in_(ids)).order_by(Item.id)):
            items[it.spotify_track_id] = it  # latest wins
        for t in tracks:
            lt = libs.get(t.get("id"))
            it = items.get(t.get("id"))
            t["status"] = {
                "in_library": bool(lt and lt.status == LibraryStatus.PRESENT.value),
                "library_status": lt.status if lt else None,
                "path": lt.path if lt else None,
                "format": lt.format if lt else None,
                "item_id": it.id if it else None,
                "state": it.state if it else None,
            }
    return tracks


@router.get("/search")
async def search(q: str = Query(min_length=1, max_length=300)) -> dict[str, Any]:
    link = parse_spotify_link(q)
    if link:
        return {"link": {"kind": link[0], "id": link[1]}}
    try:
        res = await get_ctx().spotify.search(q)
    except ServiceError as exc:
        raise _http_error(exc) from exc
    res["tracks"] = annotate(res["tracks"])
    return res


@router.get("/resolve")
async def resolve(url: str = Query(min_length=1, max_length=500)) -> dict[str, Any]:
    link = parse_spotify_link(url)
    if not link:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Not a Spotify track/album/artist/playlist link")
    return {"kind": link[0], "id": link[1]}


def _check_id(spotify_id: str) -> None:
    if not (spotify_id.isalnum() and 10 <= len(spotify_id) <= 40):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "invalid Spotify ID")


@router.get("/track/{track_id}")
async def track(track_id: str) -> dict[str, Any]:
    _check_id(track_id)
    try:
        t = await get_ctx().spotify.track(track_id)
    except ServiceError as exc:
        raise _http_error(exc) from exc
    return annotate([dict(t)])[0]


@router.get("/album/{album_id}")
async def album(album_id: str) -> dict[str, Any]:
    _check_id(album_id)
    try:
        a = dict(await get_ctx().spotify.album(album_id))
    except ServiceError as exc:
        raise _http_error(exc) from exc
    a["tracks"] = annotate([dict(t) for t in a["tracks"]])
    return a


@router.get("/artist/{artist_id}")
async def artist(artist_id: str) -> dict[str, Any]:
    _check_id(artist_id)
    sp = get_ctx().spotify
    try:
        a = dict(await sp.artist(artist_id))
        albums = await sp.artist_albums(artist_id)
    except ServiceError as exc:
        raise _http_error(exc) from exc
    a["releases"] = collapse_editions(albums)
    with session_scope() as db:
        a["monitored"] = db.scalar(select(MonitoredArtist).where(MonitoredArtist.spotify_artist_id == artist_id)) is not None
    return a


@router.get("/playlist/{playlist_id}")
async def playlist(playlist_id: str) -> dict[str, Any]:
    _check_id(playlist_id)
    try:
        p = dict(await get_ctx().spotify.playlist(playlist_id))
    except ServiceError as exc:
        raise _http_error(exc, PLAYLIST_404) from exc
    p["tracks"] = annotate([dict(t) for t in p["tracks"]])
    return p
