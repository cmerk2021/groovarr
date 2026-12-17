"""One-time (and re-runnable) library scan that upgrades existing tracks to word-synced lyrics.

Libraries built with Groovarr 1.0 only have plain ``.lrc`` lyrics. After upgrading to 1.1 the user is asked
whether to scan the whole library; this module holds the persisted prompt/progress state and the scan itself.

State machine (stored as JSON in the ``settings`` table under ``lyrics_upgrade``)::

    (none) -> pending      existing library found at first start of 1.1
           -> not_needed   fresh install (nothing to upgrade)
    pending -> running -> done
    pending -> dismissed   user declined the prompt (the scan stays available in Settings)
    running -> pending     interrupted by a restart or an error; resumes from the saved cursor
"""

from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING, Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.core.state_machine import LibraryStatus
from app.db.models import Item, LibraryTrack, Setting, utcnow
from app.db.session import session_scope
from app.services import library
from app.services.enhanced_lrc import promote_local_lrc
from app.services.lyrics import apply_to_file
from app.utils.paths import PathTraversalError, safe_join

if TYPE_CHECKING:
    from app.core.context import AppContext
    from app.tasks.scheduler import TaskLog

log = get_logger("lyrics.upgrade")

KEY = "lyrics_upgrade"
TASK = "lyrics_upgrade"
BATCH = 50
# Statuses a scan can still improve. ``enhanced`` and ``instrumental`` are final.
ELIGIBLE = ("missing", "plain", "synced")

DEFAULT: dict[str, Any] = {
    "state": "not_needed", "cursor": 0, "scanned": 0, "upgraded": 0, "improved": 0, "failed": 0,
    "total": 0, "started_at": None, "finished_at": None,
}


def _load(db: Session) -> dict[str, Any] | None:
    row = db.get(Setting, KEY)
    if row is None:
        return None
    try:
        data = json.loads(row.value)
    except ValueError:
        return None
    return {**DEFAULT, **data} if isinstance(data, dict) else None


def _save(db: Session, data: dict[str, Any]) -> None:
    row = db.get(Setting, KEY)
    value = json.dumps(data)
    if row is None:
        db.add(Setting(key=KEY, value=value, is_secret=False))
    else:
        row.value = value


def _eligible_count(db: Session) -> int:
    return db.scalar(
        select(func.count()).select_from(LibraryTrack).where(
            LibraryTrack.status == LibraryStatus.PRESENT.value, LibraryTrack.lyrics_status.in_(ELIGIBLE)
        )
    ) or 0


def init_state() -> str:
    """Run at startup: decide whether an existing library should be offered the upgrade scan."""
    with session_scope() as db:
        data = _load(db)
        if data is None:
            has_library = (db.scalar(select(func.count()).select_from(LibraryTrack)) or 0) > 0
            data = {**DEFAULT, "state": "pending" if has_library else "not_needed"}
            log.info("lyrics upgrade state initialised: %s", data["state"])
        elif data["state"] == "running":  # the process died mid-scan: offer to resume
            data["state"] = "pending"
        _save(db, data)
        return str(data["state"])


def status() -> dict[str, Any]:
    with session_scope() as db:
        data = _load(db) or dict(DEFAULT)
        data["eligible"] = _eligible_count(db)
        data["enhanced"] = db.scalar(
            select(func.count()).select_from(LibraryTrack).where(LibraryTrack.lyrics_status == "enhanced")
        ) or 0
        if data["state"] == "pending" and data["cursor"] > 0:
            data["resumable"] = True
    return data


def dismiss() -> None:
    with session_scope() as db:
        data = _load(db) or dict(DEFAULT)
        if data["state"] in ("pending", "not_needed", "done"):
            data["state"] = "dismissed"
            _save(db, data)


async def run(ctx: AppContext, tlog: TaskLog) -> str | None:
    """The scan. Resumes from the saved cursor when the previous run was interrupted."""
    s = ctx.settings.current
    if s.lyrics_mode == "off":
        return "skipped"
    music = ctx.env.music_dir
    with session_scope() as db:
        data = _load(db) or dict(DEFAULT)
        resuming = data["state"] == "pending" and data["cursor"] > 0
        if not resuming:
            data.update(cursor=0, scanned=0, upgraded=0, improved=0, failed=0)
        data.update(state="running", started_at=data["started_at"] if resuming else utcnow().isoformat() + "Z",
                    finished_at=None, total=0)
        data["total"] = data["scanned"] + _eligible_count_after(db, data["cursor"])
        _save(db, data)
    tlog.info("%s lyrics scan of %d track(s)", "resuming" if resuming else "starting", data["total"])

    completed = False
    try:
        while True:
            with session_scope() as db:
                rows = db.scalars(
                    select(LibraryTrack)
                    .where(LibraryTrack.status == LibraryStatus.PRESENT.value,
                           LibraryTrack.lyrics_status.in_(ELIGIBLE), LibraryTrack.id > data["cursor"])
                    .order_by(LibraryTrack.id).limit(BATCH)
                ).all()
                isrcs = dict(db.execute(
                    select(Item.library_track_id, Item.isrc)
                    .where(Item.library_track_id.in_([r.id for r in rows]), Item.isrc.is_not(None))
                ).all()) if rows else {}
                jobs = [(lt.id, lt.path, lt.artist.split(", ")[0], lt.title, lt.album, lt.duration_ms,
                         lt.lyrics_status, isrcs.get(lt.id)) for lt in rows]
            if not jobs:
                completed = True
                break
            for job in jobs:
                outcome = await _upgrade_one(ctx, music, job, tlog)
                data["cursor"] = job[0]
                data["scanned"] += 1
                if outcome == "enhanced":
                    data["upgraded"] += 1
                elif outcome == "improved":
                    data["improved"] += 1
                elif outcome == "failed":
                    data["failed"] += 1
            with session_scope() as db:
                _save(db, data)
    finally:
        with session_scope() as db:
            data["state"] = "done" if completed else "pending"
            data["finished_at"] = utcnow().isoformat() + "Z" if completed else None
            _save(db, data)
    return (f"scanned {data['scanned']} tracks; {data['upgraded']} upgraded to word-synced (.elrc), "
            f"{data['improved']} other lyrics improved, {data['failed']} could not be written")


def _eligible_count_after(db: Session, cursor: int) -> int:
    return db.scalar(
        select(func.count()).select_from(LibraryTrack).where(
            LibraryTrack.status == LibraryStatus.PRESENT.value, LibraryTrack.lyrics_status.in_(ELIGIBLE),
            LibraryTrack.id > cursor)
    ) or 0


async def _upgrade_one(ctx: AppContext, music: Any, job: tuple[Any, ...], tlog: TaskLog) -> str:
    """-> 'enhanced' | 'improved' | 'unchanged' | 'failed'."""
    from app.workers.processor import lookup_lyrics

    s = ctx.settings.current
    lid, rel, artist, title, album, dur, status_, isrc = job
    try:
        path = safe_join(music, rel)
    except PathTraversalError:
        return "failed"
    if not await asyncio.to_thread(path.is_file):
        return "unchanged"
    new_status = status_
    outcome = "unchanged"
    # A hand-made or older .lrc that already has word stamps only needs renaming.
    if s.lyrics_word_sync and s.lyrics_mode in ("sidecar", "both") and await asyncio.to_thread(promote_local_lrc, path):
        new_status, outcome = "enhanced", "enhanced"
        tlog.info("%s - %s: renamed existing .lrc to .elrc", artist, title)
    else:
        ly = await lookup_lyrics(ctx, artist, title, album, dur, isrc)
        if ly is not None and library.LYRICS_RANK.get(ly.status, 0) > library.LYRICS_RANK.get(status_, 0):
            try:
                await asyncio.to_thread(apply_to_file, path, ly, s.lyrics_mode, s.lyrics_word_sync)
            except Exception as exc:  # noqa: BLE001 - one bad file must not stop the scan
                tlog.warning("could not write lyrics for %s: %s", rel, exc)
                return "failed"
            new_status = ly.status
            outcome = "enhanced" if ly.status == "enhanced" else "improved"
            tlog.info("%s - %s: %s -> %s%s", artist, title, status_, new_status,
                      f" ({ly.source})" if ly.source else "")
    with session_scope() as db:
        lt = db.get(LibraryTrack, lid)
        if lt is not None:
            lt.lyrics_status = new_status
            lt.lyrics_checked_at = utcnow()
            lt.lyrics_next_check = library.next_lyrics_check(lt.added_at or utcnow(), new_status)
    return outcome


def start_error(ctx: AppContext) -> str | None:
    """Why the scan cannot start right now, or ``None``."""
    s = ctx.settings.current
    if s.lyrics_mode == "off":
        return "Lyrics are turned off in Settings."
    if not s.lyrics_word_sync:
        return "Word-synced lyrics are turned off in Settings."
    return None
