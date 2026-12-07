"""Library browsing and actions (re-queue / forget / upgrade), plus .m3u8 listing."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select

from app.api.deps import require_user
from app.api.spotify import _http_error
from app.core.context import get_ctx
from app.core.state_machine import ItemState
from app.db.models import Item, LibraryTrack
from app.db.session import session_scope
from app.services import m3u8
from app.services.errors import ServiceError
from app.services.queue import create_request

router = APIRouter(prefix="/library", tags=["library"], dependencies=[Depends(require_user)])
S = ItemState


def _lt(lt: LibraryTrack) -> dict[str, Any]:
    return {
        "id": lt.id,
        "spotify_track_id": lt.spotify_track_id,
        "spotify_album_id": lt.spotify_album_id,
        "path": lt.path,
        "title": lt.title,
        "artist": lt.artist,
        "album": lt.album,
        "album_artist": lt.album_artist,
        "duration_ms": lt.duration_ms,
        "format": lt.format,
        "bitrate": lt.bitrate,
        "lossy_source": lt.lossy_source,
        "status": lt.status,
        "adopted": lt.adopted,
        "lyrics_status": lt.lyrics_status,
        "lyrics_next_check": lt.lyrics_next_check.isoformat() + "Z" if lt.lyrics_next_check else None,
        "extra_paths": lt.extra_paths or [],
        "added_at": lt.added_at.isoformat() + "Z" if lt.added_at else None,
        "missing_since": lt.missing_since.isoformat() + "Z" if lt.missing_since else None,
    }


@router.get("")
async def list_library(
    q: str | None = Query(None, max_length=200),
    status_: str | None = Query(None, alias="status"),
    lyrics: str | None = None,
    lossy: bool | None = None,
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    with session_scope() as db:
        query = select(LibraryTrack)
        if q:
            like = f"%{q}%"
            query = query.where(or_(LibraryTrack.title.ilike(like), LibraryTrack.artist.ilike(like),
                                    LibraryTrack.album.ilike(like), LibraryTrack.path.ilike(like)))
        if status_:
            query = query.where(LibraryTrack.status == status_)
        if lyrics:
            query = query.where(LibraryTrack.lyrics_status == lyrics)
        if lossy is not None:
            query = query.where(LibraryTrack.lossy_source.is_(lossy))
        total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
        rows = db.scalars(query.order_by(LibraryTrack.album_artist, LibraryTrack.album, LibraryTrack.path)
                          .limit(limit).offset(offset)).all()
        stats = {
            "total": db.scalar(select(func.count()).select_from(LibraryTrack)) or 0,
            "missing": db.scalar(select(func.count()).select_from(LibraryTrack).where(LibraryTrack.status == "missing")) or 0,
            "lossy": db.scalar(select(func.count()).select_from(LibraryTrack).where(LibraryTrack.lossy_source.is_(True))) or 0,
            "lyrics": dict(db.execute(select(LibraryTrack.lyrics_status, func.count()).group_by(LibraryTrack.lyrics_status)).all()),
        }
        return {"tracks": [_lt(r) for r in rows], "total": total, "stats": stats}


@router.get("/playlists")
async def playlists() -> dict[str, Any]:
    return {"playlists": m3u8.list_playlists(get_ctx().env.music_dir)}


async def _requeue(track_id: int, force: bool) -> dict[str, Any]:
    ctx = get_ctx()
    engine = ctx.engine
    assert engine is not None
    with session_scope() as db:
        lt = db.get(LibraryTrack, track_id)
        if lt is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "library track not found")
        spotify_id = lt.spotify_track_id
        item = db.scalar(select(Item).where(Item.spotify_track_id == spotify_id).order_by(Item.id.desc()).limit(1))
        if item is not None and item.state in (S.COMPLETED.value, S.FAILED.value, S.UNAVAILABLE.value,
                                               S.CANCELLED.value, S.WATCHING.value):
            engine.reset_for_retry(db, item, "Re-queued from Library" + (" (upgrade)" if force else ""), force=True)
            db.commit()
            return {"ok": True, "item_id": item.id}
        if item is not None:
            return {"ok": True, "item_id": item.id, "note": "already in the queue"}
    try:
        t = await ctx.spotify.track(spotify_id)
    except ServiceError as exc:
        raise _http_error(exc) from exc
    with session_scope() as db:
        req = create_request(db, kind="track", spotify_id=spotify_id, title=t["name"],
                             subtitle=", ".join(a["name"] for a in t["artists"]), image_url=t["album"].get("image"),
                             tracks=[t])
        for it in req.items:
            it.force_download = True
        db.commit()
        rid = req.id
    ctx.wake_workers()
    return {"ok": True, "request_id": rid}


@router.post("/{track_id}/requeue")
async def requeue(track_id: int) -> dict[str, Any]:
    return await _requeue(track_id, force=False)


@router.post("/{track_id}/upgrade")
async def upgrade(track_id: int) -> dict[str, Any]:
    return await _requeue(track_id, force=True)


@router.delete("/{track_id}")
async def forget(track_id: int) -> dict[str, Any]:
    """Forget a library track (database only; files are never touched)."""
    with session_scope() as db:
        lt = db.get(LibraryTrack, track_id)
        if lt is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "library track not found")
        for it in db.scalars(select(Item).where(Item.library_track_id == lt.id)):
            it.library_track_id = None
        db.delete(lt)
    return {"ok": True}
