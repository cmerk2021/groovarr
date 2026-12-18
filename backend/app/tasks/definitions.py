"""Scheduled task implementations."""

from __future__ import annotations

import asyncio
import os
import shutil
import sqlite3
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from sqlalchemy import func, select

from app.core.state_machine import ItemState, LibraryStatus
from app.db.models import Download, Item, LibraryTrack, MonitoredArtist, utcnow
from app.db.session import session_scope
from app.services import library
from app.services.errors import ServiceError, ServiceUnavailable
from app.services.queue import create_request
from app.services.spotify import SpotifyService, album_category, edition_key
from app.services.lyrics import apply_to_file
from app.services.lyrics_upgrade import run as lyrics_upgrade_scan
from app.services.tagging import TaggingError
from app.tasks.scheduler import TaskDef, TaskLog
from app.utils.paths import PathTraversalError, safe_join

if TYPE_CHECKING:
    from app.core.context import AppContext

S = ItemState
STALE_AGE = timedelta(days=7)
BACKUPS_KEPT = 7


async def watch_retries(ctx: AppContext, tlog: TaskLog) -> str | None:
    engine = ctx.engine
    if engine is None or not ctx.health.is_up("slskd"):
        return "skipped"
    with session_scope() as db:
        user_pending = db.scalar(
            select(func.count()).select_from(Item).where(Item.state.in_([S.PENDING.value, S.SEARCHING.value]))
        ) or 0
        due = db.scalars(
            select(Item.id).where(Item.state == S.WATCHING.value, Item.next_retry_at <= utcnow())
            .order_by(Item.next_retry_at).limit(50)
        ).all()
    if not due:
        return "no watched items due"
    if user_pending:
        return f"{len(due)} watched item(s) due, deferred: user-initiated searches have priority"
    started = 0
    for item_id in due:
        if not ctx.limiter.has_spare_capacity():
            break
        if await engine.start_watch_search(item_id):
            started += 1
        await asyncio.sleep(ctx.settings.current.search_min_gap)
    return f"started {started} of {len(due)} due watch retries"


async def library_reconcile(ctx: AppContext, tlog: TaskLog) -> str | None:
    music = ctx.env.music_dir
    with session_scope() as db:
        rows = [(lt.id, lt.path, lt.status) for lt in db.scalars(select(LibraryTrack)).all()]

    def check() -> list[tuple[int, bool]]:
        out = []
        for lid, rel, _status in rows:
            try:
                out.append((lid, safe_join(music, rel).is_file()))
            except PathTraversalError:
                out.append((lid, False))
        return out

    results = await asyncio.to_thread(check)
    missing = found = 0
    with session_scope() as db:
        for lid, exists in results:
            lt = db.get(LibraryTrack, lid)
            if lt is None:
                continue
            if not exists and lt.status != LibraryStatus.MISSING.value:
                lt.status = LibraryStatus.MISSING.value
                lt.missing_since = utcnow()
                missing += 1
                tlog.warning("missing: %s", lt.path)
            elif exists and lt.status == LibraryStatus.MISSING.value:
                lt.status = LibraryStatus.PRESENT.value
                lt.missing_since = None
                found += 1
                tlog.info("back again: %s", lt.path)
    return f"checked {len(rows)} tracks; {missing} newly missing, {found} reappeared"


async def lyrics_recheck(ctx: AppContext, tlog: TaskLog) -> str | None:
    from app.workers.processor import lookup_lyrics

    s = ctx.settings.current
    if s.lyrics_mode == "off":
        return "skipped"
    music = ctx.env.music_dir
    with session_scope() as db:
        rows = db.scalars(
            select(LibraryTrack)
            .where(LibraryTrack.status == LibraryStatus.PRESENT.value,
                   LibraryTrack.lyrics_status.in_(["missing", "plain"]),
                   (LibraryTrack.lyrics_next_check.is_(None)) | (LibraryTrack.lyrics_next_check <= utcnow()))
            .order_by(LibraryTrack.lyrics_next_check)
            .limit(200)
        ).all()
        isrcs = dict(db.execute(
            select(Item.library_track_id, Item.isrc)
            .where(Item.library_track_id.in_([lt.id for lt in rows]), Item.isrc.is_not(None))
        ).all()) if rows else {}
        jobs = [(lt.id, lt.path, lt.artist.split(", ")[0], lt.title, lt.album, lt.duration_ms, lt.lyrics_status,
                 isrcs.get(lt.id)) for lt in rows]
    improved = 0
    for lid, rel, artist, title, album, dur, status, isrc in jobs:
        ly = await lookup_lyrics(ctx, artist, title, album, dur, isrc)
        new_status = ly.status if ly else "missing"
        better = library.LYRICS_RANK.get(new_status, 0) > library.LYRICS_RANK.get(status, 0)
        if better and ly is not None:
            try:
                path = safe_join(music, rel)
                await asyncio.to_thread(apply_to_file, path, ly, s.lyrics_mode, s.lyrics_word_sync)
                improved += 1
                tlog.info("%s - %s: %s -> %s", artist, title, status, new_status)
            except (OSError, TaggingError, PathTraversalError) as exc:
                tlog.warning("could not write lyrics for %s: %s", rel, exc)
                better = False
        with session_scope() as db:
            lt = db.get(LibraryTrack, lid)
            if lt is None:
                continue
            if better:
                lt.lyrics_status = new_status
            lt.lyrics_checked_at = utcnow()
            lt.lyrics_next_check = library.next_lyrics_check(lt.added_at, lt.lyrics_status)
    return f"checked {len(jobs)} tracks; improved {improved}"


async def monitored_artists(ctx: AppContext, tlog: TaskLog) -> str | None:
    with session_scope() as db:
        artists = [(a.id, a.spotify_artist_id, a.name, a.monitored_since, list(a.known_album_ids or []))
                   for a in db.scalars(select(MonitoredArtist)).all()]
    if not artists:
        return "no monitored artists"
    queued = 0
    for aid, sid, name, since, known in artists:
        try:
            albums = await ctx.spotify.artist_albums(sid, use_cache=False)
        except ServiceUnavailable as exc:
            ctx.health.report_failure("spotify", exc)
            tlog.warning("spotify unavailable: %s", exc)
            return "spotify unavailable; will retry next run"
        except ServiceError as exc:
            tlog.warning("%s: %s", name, exc)
            continue
        known_set = set(known)
        new_known = list(known)
        for alb in sorted(albums, key=lambda a: a.get("release_date") or ""):
            cat = album_category(alb)
            key = f"key:{cat}:{edition_key(alb['name'])}"
            if alb["id"] in known_set or key in known_set:
                continue
            new_known.extend([alb["id"], key])
            known_set.update([alb["id"], key])
            if cat not in ("album", "ep"):
                continue
            if (alb.get("release_date") or "") < since.strftime("%Y-%m-%d"):
                continue
            try:
                full = await ctx.spotify.album(alb["id"])
            except ServiceError as exc:
                tlog.warning("could not load %s: %s", alb["name"], exc)
                continue
            with session_scope() as db:
                create_request(
                    db, kind="album", spotify_id=full["id"], title=full["name"], subtitle=name,
                    image_url=full.get("image"), tracks=full["tracks"], source="monitor", priority=150,
                )
            queued += 1
            tlog.info("new release by %s: %s (%s)", name, full["name"], full.get("release_date"))
        with session_scope() as db:
            a = db.get(MonitoredArtist, aid)
            if a is not None:
                a.known_album_ids = new_known
                a.last_checked = utcnow()
    if queued:
        ctx.wake_workers()
    return f"checked {len(artists)} artist(s); queued {queued} new release(s)"


async def scheduled_scan(ctx: AppContext, tlog: TaskLog) -> str | None:
    if ctx.scans is None:
        return "skipped"
    ok = await ctx.scans.scan_navidrome("scheduled")
    msg = "navidrome scan " + ("triggered" if ok else "failed")
    if ctx.settings.current.slskd_share_scan:
        ok2 = await ctx.scans.scan_slskd("scheduled")
        msg += "; slskd share scan " + ("triggered" if ok2 else "failed")
    return msg


def _older_than(p: Path, age: timedelta) -> bool:
    try:
        return time.time() - p.stat().st_mtime > age.total_seconds()
    except OSError:
        return False


async def stale_cleanup(ctx: AppContext, tlog: TaskLog) -> str | None:
    """Remove only Groovarr's own leftovers. Never touches unknown files in /music or slskd's own files."""
    env = ctx.env
    removed = 0
    # 1) our temp work dirs
    if env.tmp_dir.is_dir():
        for p in env.tmp_dir.iterdir():
            if _older_than(p, STALE_AGE):
                shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
                removed += 1
                tlog.info("removed temp %s", p.name)

    # 2) staging files from interrupted moves (named by us) under /music
    def find_staging() -> list[Path]:
        out = []
        for dirpath, _dirs, files in os.walk(env.music_dir):
            for f in files:
                if f.endswith(".groovarr-tmp"):
                    p = Path(dirpath) / f
                    if _older_than(p, STALE_AGE):
                        out.append(p)
        return out

    for p in await asyncio.to_thread(find_staging):
        p.unlink(missing_ok=True)
        removed += 1
        tlog.info("removed stale staging file %s", p)

    # 3) downloads Groovarr requested that never made it through processing
    cutoff = utcnow() - STALE_AGE
    with session_scope() as db:
        rows = db.execute(
            select(Download.id, Download.username, Download.filename, Download.size, Download.transfer_id,
                   Download.local_path, Item.state)
            .join(Item, Item.id == Download.item_id)
            .where(Download.state.in_(["failed", "requested", "active", "done"]), Download.created_at < cutoff)
        ).all()
    engine = ctx.engine
    for dl_id, user, filename, size, tid, local_path, state in rows:
        if state in (S.DOWNLOADING.value, S.PROCESSING.value):
            continue
        path = Path(local_path) if local_path else (engine.locate_download(filename, size, None) if engine else None)
        if path is not None and path.is_file():
            try:
                from app.utils.paths import ensure_within

                ensure_within(env.downloads_dir, path)
                path.unlink()
                removed += 1
                tlog.info("removed leftover download %s", path.name)
                parent = path.parent
                if parent != env.downloads_dir and not any(parent.iterdir()):
                    parent.rmdir()
            except (OSError, PathTraversalError) as exc:
                tlog.warning("could not remove %s: %s", path, exc)
        if tid and ctx.health.is_up("slskd"):
            try:
                await ctx.slskd.cancel_download(user, tid, remove=True)
            except ServiceError:
                pass
        with session_scope() as db:
            d = db.get(Download, dl_id)
            if d is not None:
                d.state = "cleaned"
    purged = SpotifyService.purge_expired()
    return f"removed {removed} stale file(s); purged {purged} expired Spotify cache entries"


async def db_backup(ctx: AppContext, tlog: TaskLog) -> str | None:
    env = ctx.env
    env.backups_dir.mkdir(parents=True, exist_ok=True)
    dest = env.backups_dir / f"groovarr-{datetime.now():%Y%m%d-%H%M%S}.db"

    def backup() -> None:
        src = sqlite3.connect(str(env.db_path))
        try:
            dst = sqlite3.connect(str(dest))
            with dst:
                src.backup(dst)
            dst.close()
        finally:
            src.close()
        os.chmod(dest, 0o600)

    await asyncio.to_thread(backup)
    backups = sorted(env.backups_dir.glob("groovarr-*.db"))
    for old in backups[:-BACKUPS_KEPT]:
        old.unlink(missing_ok=True)
        tlog.info("pruned old backup %s", old.name)
    return f"backup written to {dest.name}"


async def discover_refresh(ctx: AppContext, tlog: TaskLog) -> str | None:
    from app.services.discover import run_discover

    return await run_discover(ctx, tlog, ctx.listenbrainz, ctx.musicbrainz)


TASKS: list[TaskDef] = [
    TaskDef("watch_retries", "Watch retries",
            "Re-searches watched (unavailable) tracks about hourly, only when the search budget has spare capacity.",
            300, watch_retries),
    TaskDef("library_reconcile", "Library reconcile",
            "Marks library tracks whose files disappeared as Missing (never touches files).", 86400, library_reconcile,
            min_interval=600),
    TaskDef("lyrics_recheck", "Lyrics re-check",
            "Looks again for missing lyrics and upgrades plain to synced or word-synced (daily, then weekly, "
            "then monthly).",
            6 * 3600, lyrics_recheck, min_interval=600),
    TaskDef("lyrics_upgrade", "Word-synced lyrics scan",
            "Scans the whole library and upgrades every song it can to word-synced Enhanced LRC (.elrc). "
            "Runs only when you start it.",
            30 * 86400, lyrics_upgrade_scan, min_interval=3600, manual_only=True),
    TaskDef("monitored_artists", "Monitored artists",
            "Checks monitored artists for new albums/EPs and queues them.", 12 * 3600, monitored_artists,
            min_interval=1800),
    TaskDef("scheduled_scan", "Library scan",
            "Triggers a Navidrome scan (and slskd share scan if enabled).", 86400, scheduled_scan, min_interval=600),
    TaskDef("stale_cleanup", "Stale cleanup",
            "Removes Groovarr's own temp files and failed partial downloads older than 7 days.", 86400, stale_cleanup,
            min_interval=3600),
    TaskDef("discover_refresh", "Discover refresh",
            "Builds recommendations from ListenBrainz and MusicBrainz (slowly, at low priority) and matches them on "
            "Spotify. Does nothing until Discover is turned on in Settings.",
            86400, discover_refresh, min_interval=3600),
    TaskDef("db_backup", "Database backup", "Backs up the database to /config/backups (keeps 7).", 86400, db_backup,
            min_interval=3600),
]
