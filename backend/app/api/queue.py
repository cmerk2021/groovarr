"""Requests (album/playlist/artist/track) and the track-level queue."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, or_, select

from app.api.deps import require_user
from app.core.context import get_ctx
from app.core.state_machine import CANCELLABLE, RETRYABLE, TERMINAL_STATES, ItemState
from app.db.models import Candidate, Download, Item, ItemHistory, MonitoredArtist, Request
from app.db.session import session_scope
from app.services.errors import ServiceError
from app.services.queue import (
    candidate_dict,
    create_request,
    item_actions,
    item_summary,
    request_counts,
    request_summary,
    schedule_watch,
    transition,
)
from app.services.spotify import album_category, edition_key
from app.api.spotify import _http_error
from app.utils.paths import sanitize_component

router = APIRouter(tags=["queue"], dependencies=[Depends(require_user)])
S = ItemState


class Destination(BaseModel):
    type: Literal["default", "playlist"] = "default"
    playlist_folder: str | None = Field(default=None, max_length=200)


class NewRequest(BaseModel):
    kind: Literal["track", "album", "playlist", "artist"]
    spotify_id: str = Field(min_length=10, max_length=40, pattern=r"^[A-Za-z0-9]+$")
    track_ids: list[str] | None = Field(default=None, max_length=10000)
    album_ids: list[str] | None = Field(default=None, max_length=500)
    destination: Destination = Destination()
    m3u8: str | None = Field(default=None, max_length=200)
    copy_into_folder: bool = False
    monitor: bool = False

    @field_validator("track_ids", "album_ids")
    @classmethod
    def _ids(cls, v: list[str] | None) -> list[str] | None:
        if v is not None and any(not (x.isalnum() and len(x) <= 40) for x in v):
            raise ValueError("invalid Spotify ID in list")
        return v


def _clean_name(name: str | None) -> str | None:
    if not name or not name.strip():
        return None
    base = name.strip()
    if base.lower().endswith(".m3u8"):
        base = base[:-5]
    return sanitize_component(base, "Playlist")


@router.post("/requests", status_code=201)
async def new_request(body: NewRequest) -> dict[str, Any]:
    ctx = get_ctx()
    sp = ctx.spotify
    dest_type = body.destination.type
    folder = _clean_name(body.destination.playlist_folder) if dest_type == "playlist" else None
    if dest_type == "playlist" and not folder:
        raise HTTPException(422, "A playlist folder name is required")
    m3u8_name = _clean_name(body.m3u8)
    wanted = set(body.track_ids) if body.track_ids is not None else None
    artist_meta: dict[str, Any] | None = None
    current_albums: list[dict[str, Any]] = []
    try:
        if body.kind == "track":
            t = await sp.track(body.spotify_id)
            tracks = [t]
            title, subtitle, image = t["name"], ", ".join(a["name"] for a in t["artists"]), t["album"].get("image")
        elif body.kind == "album":
            a = await sp.album(body.spotify_id)
            tracks = a["tracks"]
            title, subtitle, image = a["name"], ", ".join(x["name"] for x in a["artists"]), a.get("image")
        elif body.kind == "playlist":
            p = await sp.playlist(body.spotify_id)
            tracks = p["tracks"]
            title, subtitle, image = p["name"], f"Playlist by {p.get('owner') or 'unknown'}", p.get("image")
        else:
            artist_meta = await sp.artist(body.spotify_id)
            title, subtitle, image = f"{artist_meta['name']} discography", artist_meta["name"], artist_meta.get("image")
            tracks = []
            for album_id in body.album_ids or []:
                alb = await sp.album(album_id)
                tracks.extend(alb["tracks"])
            if body.monitor:
                current_albums = await sp.artist_albums(body.spotify_id)
    except ServiceError as exc:
        raise _http_error(exc) from exc
    if wanted is not None:
        tracks = [t for t in tracks if t["id"] in wanted]
    if not tracks and not body.monitor:
        raise HTTPException(422, "No tracks selected")

    with session_scope() as db:
        result: dict[str, Any] = {"request": None, "monitored": False}
        if tracks:
            req = create_request(
                db, kind=body.kind, spotify_id=body.spotify_id, title=title, subtitle=subtitle, image_url=image,
                tracks=tracks, destination_type=dest_type, playlist_folder=folder, m3u8_name=m3u8_name,
                copy_into_folder=body.copy_into_folder and dest_type == "playlist",
            )
            counts = request_counts(db, [req.id])
            result["request"] = request_summary(req, counts[req.id])
            result["skipped_in_queue"] = getattr(req, "skipped_in_queue", 0)
            if not req.items:
                db.delete(req)
                result["request"] = None
        if body.kind == "artist" and body.monitor and artist_meta is not None:
            existing = db.scalar(select(MonitoredArtist).where(MonitoredArtist.spotify_artist_id == body.spotify_id))
            if existing is None:
                known: list[str] = []
                for alb in current_albums:
                    known.extend([alb["id"], f"key:{album_category(alb)}:{edition_key(alb['name'])}"])
                db.add(MonitoredArtist(spotify_artist_id=body.spotify_id, name=artist_meta["name"],
                                       image_url=artist_meta.get("image"), known_album_ids=known))
            result["monitored"] = True
        db.commit()
    ctx.wake_workers()
    return result


@router.get("/requests")
async def list_requests(limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0),
                        active_only: bool = False) -> dict[str, Any]:
    with session_scope() as db:
        q = select(Request).order_by(Request.id.desc())
        if active_only:
            active = [s.value for s in S if s not in TERMINAL_STATES]
            q = q.where(Request.id.in_(select(Item.request_id).where(Item.state.in_(active))))
        total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
        reqs = db.scalars(q.limit(limit).offset(offset)).all()
        counts = request_counts(db, [r.id for r in reqs])
        return {"requests": [request_summary(r, counts.get(r.id, {})) for r in reqs], "total": total}


@router.get("/requests/{request_id}")
async def get_request(request_id: int) -> dict[str, Any]:
    with session_scope() as db:
        req = db.get(Request, request_id)
        if req is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "request not found")
        counts = request_counts(db, [req.id])
        items = db.scalars(select(Item).where(Item.request_id == req.id).order_by(Item.position)).all()
        return {**request_summary(req, counts.get(req.id, {})), "items": [item_summary(i) for i in items]}


@router.delete("/requests/{request_id}")
async def delete_request(request_id: int) -> dict[str, Any]:
    """Cancel the request's unfinished items and remove it from the queue. Library files are untouched."""
    ctx = get_ctx()
    with session_scope() as db:
        req = db.get(Request, request_id)
        if req is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "request not found")
        ids = [i.id for i in req.items if S(i.state) in CANCELLABLE]
    for item_id in ids:
        assert ctx.engine is not None
        await ctx.engine.cancel_item(item_id)
    with session_scope() as db:
        req = db.get(Request, request_id)
        if req is not None:
            db.delete(req)
    from app.core.events import bus

    bus.publish("request", {"id": request_id, "deleted": True})
    return {"ok": True, "cancelled": len(ids)}


@router.post("/requests/{request_id}/retry-failed")
async def retry_failed(request_id: int) -> dict[str, Any]:
    ctx = get_ctx()
    assert ctx.engine is not None
    n = 0
    with session_scope() as db:
        for item in db.scalars(select(Item).where(Item.request_id == request_id, Item.state == S.FAILED.value)):
            ctx.engine.reset_for_retry(db, item, "Retry requested by user")
            n += 1
    return {"ok": True, "retried": n}


# ----------------------------------------------------------------------------- items

@router.get("/queue")
async def list_items(
    state: str | None = Query(None, description="comma-separated states"),
    request_id: int | None = None,
    q: str | None = Query(None, max_length=200),
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    with session_scope() as db:
        query = select(Item)
        if state:
            states = [s for s in state.split(",") if s in {x.value for x in S}]
            query = query.where(Item.state.in_(states))
        if request_id is not None:
            query = query.where(Item.request_id == request_id)
        if q:
            like = f"%{q}%"
            query = query.where(or_(Item.title.ilike(like), Item.album.ilike(like), Item.album_artist.ilike(like)))
        total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
        items = db.scalars(query.order_by(Item.id.desc()).limit(limit).offset(offset)).all()
        counts = dict(db.execute(select(Item.state, func.count()).group_by(Item.state)).all())
        return {"items": [item_summary(i) for i in items], "total": total, "counts": counts}


@router.get("/queue/{item_id}")
async def get_item(item_id: int) -> dict[str, Any]:
    with session_scope() as db:
        item = db.get(Item, item_id)
        if item is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "item not found")
        history = db.scalars(select(ItemHistory).where(ItemHistory.item_id == item.id).order_by(ItemHistory.id)).all()
        cands = db.scalars(select(Candidate).where(Candidate.item_id == item.id).order_by(Candidate.score.desc())).all()
        dls = db.scalars(select(Download).where(Download.item_id == item.id).order_by(Download.id)).all()
        req = db.get(Request, item.request_id)
        lt = item.library_track
        return {
            **item_summary(item),
            "isrc": item.isrc,
            "release_date": item.release_date,
            "total_tracks": item.total_tracks,
            "total_discs": item.total_discs,
            "selected_candidate_id": item.selected_candidate_id,
            "request": request_summary(req, {}) if req else None,
            "library_path": lt.path if lt else None,
            "lyrics_status": lt.lyrics_status if lt else None,
            "history": [{"id": h.id, "state": h.state, "detail": h.detail, "ts": h.ts.isoformat() + "Z"} for h in history],
            "candidates": [candidate_dict(c) for c in cands],
            "downloads": [
                {"id": d.id, "username": d.username, "filename": d.filename, "size": d.size, "state": d.state,
                 "slskd_state": d.slskd_state, "created_at": d.created_at.isoformat() + "Z",
                 "finished_at": d.finished_at.isoformat() + "Z" if d.finished_at else None}
                for d in dls
            ],
            "actions": item_actions(item),
        }


def _apply(item: Item, action: str, db: Any) -> None:
    ctx = get_ctx()
    engine = ctx.engine
    assert engine is not None
    st = S(item.state)
    if action == "retry":
        if st not in RETRYABLE:
            raise HTTPException(status.HTTP_409_CONFLICT, f"cannot retry an item that is {st.value}")
        engine.reset_for_retry(db, item, "Retry requested by user")
    elif action == "watch":
        if st not in (S.UNAVAILABLE, S.FAILED):
            raise HTTPException(status.HTTP_409_CONFLICT, "only unavailable or failed items can be watched")
        item.is_watch_retry = True
        item.attempts = 0
        schedule_watch(item)
        transition(db, item, S.WATCHING, f"Watching: will retry around {item.next_retry_at:%H:%M} UTC")
    elif action == "unwatch":
        if st != S.WATCHING:
            raise HTTPException(status.HTTP_409_CONFLICT, "item is not being watched")
        item.is_watch_retry = False
        item.next_retry_at = None
        transition(db, item, S.UNAVAILABLE, "Stopped watching")
    elif action == "redownload":
        if st != S.COMPLETED:
            raise HTTPException(status.HTTP_409_CONFLICT, "only completed items can be re-downloaded")
        engine.reset_for_retry(db, item, "Re-download / upgrade requested", force=True)
    elif action == "reject":
        if st != S.AWAITING_APPROVAL:
            raise HTTPException(status.HTTP_409_CONFLICT, "item is not awaiting approval")
        transition(db, item, S.UNAVAILABLE, "All candidates rejected by user")
    elif action == "remove":
        if st not in TERMINAL_STATES:
            raise HTTPException(status.HTTP_409_CONFLICT, "cancel the item before removing it")
        db.delete(item)
    else:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"unknown action {action}")


@router.post("/queue/{item_id}/{action}")
async def item_action(item_id: int, action: Literal["retry", "cancel", "watch", "unwatch", "redownload", "reject", "remove"]) -> dict[str, Any]:
    ctx = get_ctx()
    if action == "cancel":
        with session_scope() as db:
            item = db.get(Item, item_id)
            if item is None:
                raise HTTPException(status.HTTP_404_NOT_FOUND, "item not found")
            if S(item.state) not in CANCELLABLE:
                raise HTTPException(status.HTTP_409_CONFLICT, f"cannot cancel an item that is {item.state}")
        assert ctx.engine is not None
        await ctx.engine.cancel_item(item_id)
        return {"ok": True}
    with session_scope() as db:
        item = db.get(Item, item_id)
        if item is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "item not found")
        _apply(item, action, db)
        db.commit()
    if action == "remove":
        from app.core.events import bus

        bus.publish("item", {"id": item_id, "deleted": True})
    ctx.wake_workers()
    return {"ok": True}


class BulkAction(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=5000)
    action: Literal["retry", "cancel", "watch", "unwatch", "remove"]


@router.post("/queue/bulk")
async def bulk(body: BulkAction) -> dict[str, Any]:
    ctx = get_ctx()
    done, skipped = 0, 0
    if body.action == "cancel":
        assert ctx.engine is not None
        for item_id in body.ids:
            with session_scope() as db:
                item = db.get(Item, item_id)
                ok = item is not None and S(item.state) in CANCELLABLE
            if ok:
                await ctx.engine.cancel_item(item_id)
                done += 1
            else:
                skipped += 1
        return {"ok": True, "done": done, "skipped": skipped}
    with session_scope() as db:
        for item_id in body.ids:
            item = db.get(Item, item_id)
            if item is None:
                skipped += 1
                continue
            try:
                _apply(item, body.action, db)
                done += 1
            except HTTPException:
                skipped += 1
        db.commit()
    from app.core.events import bus

    bus.publish("request", {"bulk": True})
    ctx.wake_workers()
    return {"ok": True, "done": done, "skipped": skipped}


class ClearBody(BaseModel):
    states: list[Literal["completed", "cancelled", "failed", "unavailable"]] = ["completed"]


@router.post("/queue/clear")
async def clear(body: ClearBody) -> dict[str, Any]:
    """Remove finished items from the queue view (library files are untouched); drop empty requests."""
    with session_scope() as db:
        items = db.scalars(select(Item).where(Item.state.in_(body.states))).all()
        n = len(items)
        req_ids = {i.request_id for i in items}
        for i in items:
            db.delete(i)
        db.flush()
        for rid in req_ids:
            if not db.scalar(select(func.count()).select_from(Item).where(Item.request_id == rid)):
                r = db.get(Request, rid)
                if r is not None:
                    db.delete(r)
        db.commit()
    from app.core.events import bus

    bus.publish("request", {"cleared": n})
    return {"ok": True, "removed": n}


# -------------------------------------------------------------------------- approvals

@router.get("/approvals")
async def approvals() -> dict[str, Any]:
    with session_scope() as db:
        items = db.scalars(select(Item).where(Item.state == S.AWAITING_APPROVAL.value).order_by(Item.id)).all()
        out = []
        for i in items:
            cands = db.scalars(
                select(Candidate).where(Candidate.item_id == i.id, Candidate.tried.is_(False))
                .order_by(Candidate.score.desc()).limit(8)
            ).all()
            out.append({**item_summary(i), "candidates": [candidate_dict(c) for c in cands]})
        return {"items": out}


class Approve(BaseModel):
    candidate_id: int


@router.post("/approvals/{item_id}/approve")
async def approve(item_id: int, body: Approve) -> dict[str, Any]:
    ctx = get_ctx()
    assert ctx.engine is not None
    with session_scope() as db:
        item = db.get(Item, item_id)
        if item is None or item.state != S.AWAITING_APPROVAL.value:
            raise HTTPException(status.HTTP_409_CONFLICT, "item is not awaiting approval")
        try:
            ctx.engine.approve(db, item, body.candidate_id)
        except ValueError as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
        db.commit()
    return {"ok": True}


@router.post("/approvals/{item_id}/research")
async def research(item_id: int) -> dict[str, Any]:
    ctx = get_ctx()
    assert ctx.engine is not None
    with session_scope() as db:
        item = db.get(Item, item_id)
        if item is None or item.state != S.AWAITING_APPROVAL.value:
            raise HTTPException(status.HTTP_409_CONFLICT, "item is not awaiting approval")
        ctx.engine.reset_for_retry(db, item, "Search again requested by user")
        db.commit()
    return {"ok": True}


@router.get("/wanted")
async def wanted() -> dict[str, Any]:
    with session_scope() as db:
        items = db.scalars(
            select(Item).where(Item.state.in_([S.UNAVAILABLE.value, S.WATCHING.value])).order_by(Item.state, Item.id.desc())
        ).all()
        monitored = db.scalars(select(MonitoredArtist).order_by(MonitoredArtist.name)).all()
        return {
            "items": [item_summary(i) for i in items],
            "monitored_artists": [
                {"id": m.id, "spotify_artist_id": m.spotify_artist_id, "name": m.name, "image_url": m.image_url,
                 "monitored_since": m.monitored_since.isoformat() + "Z",
                 "last_checked": m.last_checked.isoformat() + "Z" if m.last_checked else None}
                for m in monitored
            ],
        }


@router.delete("/monitored/{monitor_id}")
async def unmonitor(monitor_id: int) -> dict[str, Any]:
    with session_scope() as db:
        m = db.get(MonitoredArtist, monitor_id)
        if m is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "not monitored")
        db.delete(m)
    return {"ok": True}


class MonitorBody(BaseModel):
    spotify_artist_id: str = Field(min_length=10, max_length=40, pattern=r"^[A-Za-z0-9]+$")


@router.post("/monitored")
async def monitor(body: MonitorBody) -> dict[str, Any]:
    ctx = get_ctx()
    try:
        artist = await ctx.spotify.artist(body.spotify_artist_id)
        albums = await ctx.spotify.artist_albums(body.spotify_artist_id)
    except ServiceError as exc:
        raise _http_error(exc) from exc
    with session_scope() as db:
        if db.scalar(select(MonitoredArtist).where(MonitoredArtist.spotify_artist_id == body.spotify_artist_id)):
            return {"ok": True}
        known: list[str] = []
        for alb in albums:
            known.extend([alb["id"], f"key:{album_category(alb)}:{edition_key(alb['name'])}"])
        db.add(MonitoredArtist(spotify_artist_id=body.spotify_artist_id, name=artist["name"],
                               image_url=artist.get("image"), known_album_ids=known))
    return {"ok": True}
