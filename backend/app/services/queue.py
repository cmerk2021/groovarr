"""Queue operations: state transitions (with history + SSE), summaries, request creation."""

from __future__ import annotations

import random
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.events import bus
from app.core.logging import get_logger
from app.core.state_machine import CANCELLABLE, RETRYABLE, TERMINAL_STATES, ItemState, assert_transition
from app.db.models import Candidate, Item, ItemHistory, Request, utcnow

log = get_logger("queue")

WATCH_INTERVAL = timedelta(hours=1)
WATCH_JITTER_MINUTES = 15


def transition(
    session: Session,
    item: Item,
    target: ItemState,
    detail: str | None = None,
    *,
    error: str | None = None,
    stage: str | None = None,
) -> None:
    """The only way an item changes state. Validates, records history, publishes SSE."""
    new_state = assert_transition(item.state, target)
    item.state = new_state.value
    item.updated_at = utcnow()
    if new_state == ItemState.FAILED:
        item.failed_stage = stage
        item.error = error or detail
    elif new_state in (ItemState.PENDING, ItemState.COMPLETED):
        item.failed_stage = None
        item.error = None
    if new_state != ItemState.DOWNLOADING:
        item.progress = 0.0 if new_state != ItemState.COMPLETED else 100.0
    session.add(ItemHistory(item_id=item.id, state=new_state.value, detail=detail or error))
    session.flush()
    log.info(
        "item %s -> %s%s", item.id, new_state.value, f": {detail or error}" if (detail or error) else "",
        extra={"item_id": item.id, "state": new_state.value},
    )
    bus.publish("item", item_summary(item))


def add_history(session: Session, item: Item, detail: str) -> None:
    """Timeline note without a state change (e.g. 'album folder search found 8/10')."""
    session.add(ItemHistory(item_id=item.id, state=item.state, detail=detail))
    session.flush()


def publish_item(item: Item) -> None:
    bus.publish("item", item_summary(item))


def schedule_watch(item: Item) -> None:
    jitter = random.uniform(-WATCH_JITTER_MINUTES, WATCH_JITTER_MINUTES)
    item.next_retry_at = utcnow() + WATCH_INTERVAL + timedelta(minutes=jitter)
    if item.watch_since is None:
        item.watch_since = utcnow()


def item_actions(item: Item) -> list[str]:
    """User actions valid for the item's current state (mirrors the API's checks)."""
    st = ItemState(item.state)
    acts: list[str] = []
    if st in RETRYABLE:
        acts.append("retry")
    if st in CANCELLABLE:
        acts.append("cancel")
    if st in (ItemState.UNAVAILABLE, ItemState.FAILED):
        acts.append("watch")
    if st == ItemState.WATCHING:
        acts.append("unwatch")
    if st == ItemState.COMPLETED:
        acts.append("redownload")
    if st in TERMINAL_STATES:
        acts.append("remove")
    if st == ItemState.AWAITING_APPROVAL:
        acts.extend(["approve", "reject"])
    return acts


# States in which a track is still "in the queue"; re-requesting it must not duplicate it.
IN_QUEUE_STATES = [s.value for s in ItemState if s not in TERMINAL_STATES]


def item_summary(item: Item) -> dict[str, Any]:
    return {
        "id": item.id,
        "request_id": item.request_id,
        "position": item.position,
        "state": item.state,
        "title": item.title,
        "artists": item.artists or [],
        "album": item.album,
        "album_artist": item.album_artist,
        "track_number": item.track_number,
        "disc_number": item.disc_number,
        "duration_ms": item.duration_ms,
        "spotify_track_id": item.spotify_track_id,
        "spotify_album_id": item.spotify_album_id,
        "image_url": item.image_url,
        "progress": round(item.progress or 0.0, 1),
        "attempts": item.attempts,
        "failed_stage": item.failed_stage,
        "error": item.error,
        "note": item.note,
        "lossy_source": item.lossy_source,
        "source_format": item.source_format,
        "next_retry_at": item.next_retry_at.isoformat() + "Z" if item.next_retry_at else None,
        "library_track_id": item.library_track_id,
        "created_at": item.created_at.isoformat() + "Z" if item.created_at else None,
        "updated_at": item.updated_at.isoformat() + "Z" if item.updated_at else None,
        "actions": item_actions(item),
    }


def candidate_dict(c: Candidate) -> dict[str, Any]:
    return {
        "id": c.id,
        "username": c.username,
        "filename": c.filename,
        "size": c.size,
        "extension": c.extension,
        "bitrate": c.bitrate,
        "sample_rate": c.sample_rate,
        "bit_depth": c.bit_depth,
        "length": c.length,
        "upload_speed": c.upload_speed,
        "free_slot": c.free_slot,
        "queue_length": c.queue_length,
        "score": c.score,
        "breakdown": c.breakdown,
        "via_album_folder": c.via_album_folder,
        "tried": c.tried,
    }


def request_counts(session: Session, request_ids: list[int]) -> dict[int, dict[str, int]]:
    if not request_ids:
        return {}
    rows = session.execute(
        select(Item.request_id, Item.state, func.count())
        .where(Item.request_id.in_(request_ids))
        .group_by(Item.request_id, Item.state)
    ).all()
    out: dict[int, dict[str, int]] = {rid: {} for rid in request_ids}
    for rid, state, count in rows:
        out[rid][state] = count
    return out


def request_summary(req: Request, counts: dict[str, int]) -> dict[str, Any]:
    total = sum(counts.values())
    done = counts.get(ItemState.COMPLETED.value, 0)
    return {
        "id": req.id,
        "kind": req.kind,
        "spotify_id": req.spotify_id,
        "title": req.title,
        "subtitle": req.subtitle,
        "image_url": req.image_url,
        "destination_type": req.destination_type,
        "playlist_folder": req.playlist_folder,
        "m3u8_name": req.m3u8_name,
        "copy_into_folder": req.copy_into_folder,
        "source": req.source,
        "created_at": req.created_at.isoformat() + "Z",
        "total": total,
        "done": done,
        "counts": counts,
    }


def create_request(
    session: Session,
    *,
    kind: str,
    spotify_id: str | None,
    title: str,
    subtitle: str | None,
    image_url: str | None,
    tracks: list[dict[str, Any]],
    destination_type: str = "default",
    playlist_folder: str | None = None,
    m3u8_name: str | None = None,
    copy_into_folder: bool = False,
    source: str = "user",
    priority: int = 100,
) -> Request:
    """Create a Request and one PENDING Item per (normalized Spotify) track.

    Tracks that already have an unfinished item (pending, downloading, awaiting approval,
    watching, ...) are skipped so the same file is never fetched twice; the number skipped
    is available as ``req.skipped_in_queue``.
    """
    req = Request(
        kind=kind,
        spotify_id=spotify_id,
        title=title,
        subtitle=subtitle,
        image_url=image_url,
        destination_type=destination_type,
        playlist_folder=playlist_folder,
        m3u8_name=m3u8_name,
        copy_into_folder=copy_into_folder,
        source=source,
    )
    session.add(req)
    session.flush()
    ids = [t["id"] for t in tracks if t.get("id")]
    already = set(session.scalars(
        select(Item.spotify_track_id).where(Item.spotify_track_id.in_(ids), Item.state.in_(IN_QUEUE_STATES))
    ).all()) if ids else set()
    seen: set[str] = set()
    skipped = 0
    for pos, t in enumerate(tracks):
        if not t.get("id") or t["id"] in seen:
            continue
        seen.add(t["id"])
        if t["id"] in already:
            skipped += 1
            continue
        album = t.get("album") or {}
        album_artists = album.get("artists") or []
        item = Item(
            request_id=req.id,
            position=pos,
            state=ItemState.PENDING.value,
            priority=priority,
            spotify_track_id=t["id"],
            spotify_album_id=album.get("id"),
            title=t.get("name") or "",
            artists=[a["name"] for a in t.get("artists") or []],
            artist_ids=[a.get("id") for a in t.get("artists") or []],
            album=album.get("name") or "",
            album_artist=(album_artists[0]["name"] if album_artists else (t.get("artists") or [{"name": ""}])[0]["name"]),
            track_number=t.get("track_number") or 1,
            disc_number=t.get("disc_number") or 1,
            total_tracks=album.get("total_tracks") or 1,
            total_discs=1,
            duration_ms=t.get("duration_ms") or 0,
            isrc=t.get("isrc"),
            release_date=album.get("release_date"),
            explicit=bool(t.get("explicit")),
            image_url=album.get("image"),
        )
        session.add(item)
        session.flush()
        session.add(ItemHistory(item_id=item.id, state=item.state, detail=f"Queued from {kind} request"))
    session.flush()
    req.skipped_in_queue = skipped  # type: ignore[attr-defined]
    bus.publish("request", {"id": req.id})
    log.info("request %s created: %s %r with %d tracks (%d already queued)", req.id, kind, title,
             len(seen) - skipped, skipped)
    return req
