"""The queue engine: prepares, searches, matches, downloads and hands items to processing.

Concurrency model: everything runs on the event loop. Database sessions are short and
never held across an ``await`` after a write (see app.db.session), so SQLite never
blocks the loop. All work is DB-driven, so a restart simply resumes from the stored
states (with a small resync step for in-flight work).
"""

from __future__ import annotations

import asyncio
import time
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlalchemy import func, select

from app.core.logging import get_logger
from app.core.state_machine import ItemState
from app.db.models import Blacklist, Candidate, Download, Item, Request, utcnow
from app.db.session import session_scope
from app.services import library
from app.services.errors import NotFound, ServiceError, ServiceUnavailable
from app.services.matching import best_folder, files_from_responses, rank_for_track
from app.services.queue import add_history, publish_item, schedule_watch, transition
from app.services.scoring import ScoringConfig, TrackTarget
from app.services.slskd import transfer_failed, transfer_finished, transfer_succeeded
from app.utils.normalize import build_search_query, core_title, normalize, parse_filename, split_remote_path
from app.utils.paths import PathTraversalError, map_remote_path, safe_join

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.core.context import AppContext

log = get_logger("engine")

S = ItemState
MISSING_TRANSFER_GRACE = 120  # seconds before a transfer absent from slskd counts as failed
LOCATE_RETRIES = 10


def target_for(item: Item) -> TrackTarget:
    return TrackTarget(
        title=item.title,
        artists=list(item.artists or []),
        album=item.album,
        album_artist=item.album_artist,
        track_number=item.track_number,
        disc_number=item.disc_number,
        duration_ms=item.duration_ms,
    )


def query_variants(item: Item) -> list[str]:
    artist = (item.artists or [item.album_artist])[0] if (item.artists or item.album_artist) else ""
    title = core_title(item.title)
    queries = [build_search_query(artist, title)]
    if item.album_artist and normalize(item.album_artist) != normalize(artist):
        queries.append(build_search_query(item.album_artist, title))
    elif len(normalize(title)) >= 8:
        queries.append(build_search_query(title, core_title(item.album)))
    out: list[str] = []
    for q in queries:
        if q and q not in out:
            out.append(q)
    return out


class QueueEngine:
    def __init__(self, ctx: AppContext) -> None:
        self.ctx = ctx
        self._wake = asyncio.Event()
        self._inflight: set[int] = set()
        self._search_tasks = 0
        self._processing: set[int] = set()
        self._search_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}
        self._locate_failures: dict[int, int] = {}
        self._last_published_progress: dict[int, float] = {}

    # ------------------------------------------------------------------ utils
    @property
    def settings(self):  # type: ignore[no-untyped-def]
        return self.ctx.settings.current

    def wake(self) -> None:
        self._wake.set()

    def scoring_config(self) -> ScoringConfig:
        s = self.settings
        return ScoringConfig(duration_tolerance=s.duration_tolerance, min_lossy_bitrate=s.min_lossy_bitrate)

    def status(self) -> dict[str, Any]:
        return {
            "searches_in_flight": self._search_tasks,
            "processing": len(self._processing),
            "limiter": self.ctx.limiter.snapshot(),
            "search_cache_entries": len(self._search_cache),
        }

    @staticmethod
    def _blacklist(db: Session) -> set[tuple[str, str]]:
        return {(b.username, b.filename) for b in db.scalars(select(Blacklist)).all()}

    # ------------------------------------------------------------------ loops
    async def run(self) -> None:
        await self.resync_on_startup()
        await asyncio.gather(self._dispatch_loop(), self._monitor_loop())

    async def _dispatch_loop(self) -> None:
        while True:
            try:
                await self.dispatch_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("dispatcher iteration failed")
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=2.0)
            except TimeoutError:
                pass
            self._wake.clear()

    async def _monitor_loop(self) -> None:
        while True:
            try:
                await self.monitor_downloads()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("download monitor iteration failed")
            await asyncio.sleep(2.0)

    async def dispatch_once(self) -> None:
        health = self.ctx.health
        await self._prepare_pending()
        self._dispatch_processing()
        if health.is_up("slskd") and not health.disk_low:
            self._dispatch_searches()
            await self._start_downloads()

    # --------------------------------------------------------------- resync
    async def resync_on_startup(self) -> None:
        with session_scope() as db:
            for item in db.scalars(select(Item).where(Item.state == S.SEARCHING.value)).all():
                if item.is_watch_retry:
                    transition(db, item, S.WATCHING, "Search interrupted by restart")
                    schedule_watch(item)
                else:
                    transition(db, item, S.PENDING, "Search interrupted by restart; will search again")
            for item in db.scalars(select(Item).where(Item.state == S.MATCHING.value)).all():
                if item.selected_candidate_id is None:
                    transition(db, item, S.PENDING, "Matching interrupted by restart; will search again")
            for item in db.scalars(select(Item).where(Item.state == S.PROCESSING.value)).all():
                item.next_retry_at = None
            n = db.scalar(select(func.count()).select_from(Item).where(Item.state == S.DOWNLOADING.value)) or 0
        if n:
            log.info("resyncing %d in-flight downloads with slskd", n)

    # -------------------------------------------------------------- prepare
    async def _prepare_pending(self) -> None:
        with session_scope() as db:
            ids = db.scalars(
                select(Item.id)
                .where(Item.state == S.PENDING.value, Item.prepared.is_(False))
                .order_by(Item.priority, Item.id)
                .limit(500)
            ).all()
        deadline = time.monotonic() + 3.0
        for item_id in ids:
            if item_id in self._inflight:
                continue
            ok = await self.prepare_item(item_id)
            if not ok or time.monotonic() > deadline:
                break

    async def prepare_item(self, item_id: int) -> bool:
        """Fill album totals from Spotify and detect existing library files. False = Spotify down."""
        with session_scope() as db:
            item = db.get(Item, item_id)
            if item is None or item.state != S.PENDING.value or item.prepared:
                return True
            album_id = item.spotify_album_id
        album: dict[str, Any] | None = None
        if album_id:
            try:
                album = await self.ctx.spotify.album(album_id)
                self.ctx.health.report_ok("spotify")
            except NotFound:
                album = None
            except ServiceUnavailable as exc:
                self.ctx.health.report_failure("spotify", exc)
                return False
            except ServiceError as exc:
                log.warning("album lookup failed for item %s: %s", item_id, exc, extra={"item_id": item_id})
        retag: tuple[int, Path] | None = None
        with session_scope() as db:
            item = db.get(Item, item_id)
            if item is None or item.state != S.PENDING.value:
                return True
            if album:
                item.total_tracks = album.get("total_tracks") or item.total_tracks
                item.total_discs = album.get("total_discs") or 1
                item.release_date = album.get("release_date") or item.release_date
                item.image_url = album.get("image") or item.image_url
                if album.get("artists"):
                    item.album_artist = album["artists"][0]["name"]
            item.prepared = True
            if not item.force_download:
                req = db.get(Request, item.request_id)
                assert req is not None
                music = self.ctx.env.music_dir
                try:
                    hit = library.find_existing(db, self.settings, music, item, req)
                except (OSError, PathTraversalError) as exc:
                    log.warning("library lookup failed: %s", exc, extra={"item_id": item_id})
                    hit = None
                if hit:
                    lt, path = hit
                    lt, note = library.complete_existing(db, self.settings, music, item, req, lt, path)
                    item.note = note
                    transition(db, item, S.COMPLETED, note)
                    if lt.adopted and self.settings.retag_existing:
                        retag = (item.id, path)
            publish_item(item)
        if retag:
            from app.workers.processor import retag_existing

            self.ctx.spawn(retag_existing(self.ctx, *retag), name=f"retag-{retag[0]}")
        self.wake()
        return True

    # ------------------------------------------------------------- searching
    def _dispatch_searches(self) -> None:
        free = self.settings.max_concurrent_searches - self._search_tasks
        if free <= 0:
            return
        with session_scope() as db:
            pending = db.scalars(
                select(Item)
                .where(Item.state == S.PENDING.value, Item.prepared.is_(True))
                .order_by(Item.priority, Item.id)
                .limit(200)
            ).all()
            # Album groups with siblings still being prepared wait, so the folder search sees them all.
            unprepared_groups = set(db.execute(
                select(Item.request_id, Item.spotify_album_id)
                .where(Item.state == S.PENDING.value, Item.prepared.is_(False), Item.spotify_album_id.is_not(None))
                .distinct()
            ).all())
            groups: dict[tuple[int, str], list[int]] = {}
            for it in pending:
                if it.spotify_album_id and not it.album_search_done:
                    groups.setdefault((it.request_id, it.spotify_album_id), []).append(it.id)
            launched: set[int] = set()
            jobs: list[tuple[str, list[int]]] = []
            for it in pending:
                if free <= 0:
                    break
                if it.id in self._inflight or it.id in launched:
                    continue
                if not it.album_search_done and (it.request_id, it.spotify_album_id) in unprepared_groups:
                    continue
                group = groups.get((it.request_id, it.spotify_album_id or ""), [])
                group = [g for g in group if g not in self._inflight and g not in launched]
                if not it.album_search_done and len(group) >= 2:
                    jobs.append(("album", group))
                    launched.update(group)
                else:
                    jobs.append(("track", [it.id]))
                    launched.add(it.id)
                free -= 1
        for kind, ids in jobs:
            self._inflight.update(ids)
            self._search_tasks += 1
            if kind == "album":
                self.ctx.spawn(self._run_search(self._search_album(ids), ids), name=f"album-search-{ids[0]}")
            else:
                self.ctx.spawn(self._run_search(self._search_track(ids[0]), ids), name=f"search-{ids[0]}")

    async def start_watch_search(self, item_id: int) -> bool:
        """Called by the watch task. Returns False if the item can't start now."""
        if item_id in self._inflight or not self.ctx.health.is_up("slskd") or self.ctx.health.disk_low:
            return False
        self._inflight.add(item_id)
        self._search_tasks += 1
        self.ctx.spawn(self._run_search(self._search_track(item_id, background=True), [item_id]), name=f"watch-{item_id}")
        return True

    async def _run_search(self, coro: Any, ids: list[int]) -> None:
        try:
            await coro
        except Exception:
            log.exception("search task crashed for items %s", ids)
            with session_scope() as db:
                for item_id in ids:
                    item = db.get(Item, item_id)
                    if item and item.state == S.SEARCHING.value:
                        transition(db, item, S.FAILED, error="internal error during search", stage="search")
        finally:
            self._search_tasks -= 1
            self._inflight.difference_update(ids)
            self.wake()

    async def _search(self, query: str, background: bool = False) -> list[dict[str, Any]]:
        ttl = self.settings.search_cache_ttl
        now = time.monotonic()
        key = normalize(query)
        cached = self._search_cache.get(key)
        if cached and now - cached[0] < ttl:
            return cached[1]
        async with self.ctx.limiter.slot(background=background):
            log.debug("searching soulseek: %s", query)
            responses = await self.ctx.slskd.search(query, self.settings.slskd_search_timeout)
        self.ctx.health.report_ok("slskd")
        if ttl > 0:
            self._search_cache[key] = (time.monotonic(), responses)
            if len(self._search_cache) > 500:
                cutoff = time.monotonic() - ttl
                self._search_cache = {k: v for k, v in self._search_cache.items() if v[0] >= cutoff}
        return responses

    def _park_after_outage(self, db: Session, item: Item, exc: Exception) -> None:
        msg = f"slskd unavailable ({getattr(exc, 'message', exc)}); waiting to resume"
        if item.is_watch_retry:
            transition(db, item, S.WATCHING, msg)
            schedule_watch(item)
        else:
            transition(db, item, S.PENDING, msg)

    async def _search_track(self, item_id: int, background: bool = False) -> None:
        with session_scope() as db:
            item = db.get(Item, item_id)
            if item is None:
                return
            if background:
                if item.state != S.WATCHING.value:
                    return
                item.is_watch_retry = True
            elif item.state != S.PENDING.value:
                return
            transition(db, item, S.SEARCHING, "Watch retry: searching Soulseek" if background else "Searching Soulseek")
            target = target_for(item)
            queries = query_variants(item)
            blacklist = self._blacklist(db)
        cfg = self.scoring_config()
        auto = self.settings.auto_threshold
        found: dict[tuple[str, str], Any] = {}
        total_results = 0
        for q in queries:
            try:
                responses = await self._search(q, background=background)
            except ServiceUnavailable as exc:
                self.ctx.health.report_failure("slskd", exc)
                with session_scope() as db:
                    item = db.get(Item, item_id)
                    if item and item.state == S.SEARCHING.value:
                        self._park_after_outage(db, item, exc)
                return
            except ServiceError as exc:
                log.warning("search %r failed: %s", q, exc, extra={"item_id": item_id})
                continue
            files = files_from_responses(responses, blacklist)
            total_results += len(files)
            for sf in rank_for_track(target, files, cfg):
                k = (sf.file.username, sf.file.filename)
                if k not in found or found[k].score < sf.score:
                    found[k] = sf
            if found and max(f.score for f in found.values()) >= auto:
                break
        with session_scope() as db:
            item = db.get(Item, item_id)
            if item is None or item.state != S.SEARCHING.value:
                return
            ranked = sorted(found.values(), key=lambda s: s.score, reverse=True)
            self._store_candidates(db, item, ranked, via_folder=False)
            transition(
                db, item, S.MATCHING,
                f"{total_results} audio files found; {len(ranked)} scored candidates (queries: {' | '.join(queries)})",
            )
            self.decide(db, item)

    async def _search_album(self, item_ids: list[int]) -> None:
        with session_scope() as db:
            items = [db.get(Item, i) for i in item_ids]
            items = [i for i in items if i is not None and i.state == S.PENDING.value]
            if not items:
                return
            first = items[0]
            query = build_search_query(first.album_artist, core_title(first.album))
            for it in items:
                transition(db, it, S.SEARCHING, f"Looking for one Soulseek folder with {len(items)} tracks of '{first.album}'")
            targets = [target_for(i) for i in items]
            ids = [i.id for i in items]
            blacklist = self._blacklist(db)
        try:
            responses = await self._search(query)
        except ServiceUnavailable as exc:
            self.ctx.health.report_failure("slskd", exc)
            with session_scope() as db:
                for i in ids:
                    item = db.get(Item, i)
                    if item and item.state == S.SEARCHING.value:
                        self._park_after_outage(db, item, exc)
            return
        except ServiceError as exc:
            log.warning("album search failed: %s", exc)
            responses = []
        cfg = self.scoring_config()
        s = self.settings
        files = files_from_responses(responses, blacklist)
        match = best_folder(targets, files, cfg, float(s.floor_threshold))
        with session_scope() as db:
            for idx, item_id in enumerate(ids):
                item = db.get(Item, item_id)
                if item is None or item.state != S.SEARCHING.value:
                    continue
                item.album_search_done = True
                assigned = match.assignments.get(idx) if match else None
                if match and assigned and assigned.score >= s.auto_threshold:
                    self._store_candidates(db, item, [assigned], via_folder=True)
                    transition(
                        db, item, S.MATCHING,
                        f"Matched in album folder {match.username}:{match.directory} "
                        f"(covers {len(match.assignments)}/{len(ids)} tracks, folder score {match.score})",
                    )
                    self.decide(db, item)
                else:
                    if assigned:
                        self._store_candidates(db, item, [assigned], via_folder=True)
                    transition(db, item, S.PENDING, "No confident album-folder match; using per-track search")

    def _store_candidates(self, db: Session, item: Item, ranked: list[Any], via_folder: bool) -> None:
        existing = {(c.username, c.filename): c for c in db.scalars(select(Candidate).where(Candidate.item_id == item.id))}
        for sf in ranked:
            f = sf.file
            key = (f.username, f.filename)
            bd = dict(sf.result.breakdown)
            if sf.result.notes:
                bd["_notes"] = sf.result.notes  # type: ignore[assignment]
            if key in existing:
                c = existing[key]
                if not c.tried:
                    c.score = sf.score
                    c.breakdown = bd
                    c.via_album_folder = c.via_album_folder or via_folder
                continue
            db.add(
                Candidate(
                    item_id=item.id, username=f.username, filename=f.filename, size=f.size, extension=f.ext,
                    bitrate=f.bitrate, sample_rate=f.sample_rate, bit_depth=f.bit_depth, length=f.length,
                    upload_speed=f.upload_speed, free_slot=f.free_slot, queue_length=f.queue_length,
                    score=sf.score, breakdown=bd, via_album_folder=via_folder,
                )
            )
        db.flush()
        # keep the table small: at most 15 untried candidates per item
        rows = db.scalars(
            select(Candidate).where(Candidate.item_id == item.id, Candidate.tried.is_(False)).order_by(Candidate.score.desc())
        ).all()
        for c in rows[15:]:
            db.delete(c)
        db.flush()

    # -------------------------------------------------------------- decide
    def decide(self, db: Session, item: Item, after_failure: bool = False, reason: str = "") -> None:
        """Pick what happens to an item in MATCHING based on its untried candidates."""
        s = self.settings
        blacklist = self._blacklist(db)
        cands = [
            c for c in db.scalars(
                select(Candidate).where(Candidate.item_id == item.id, Candidate.tried.is_(False)).order_by(Candidate.score.desc())
            ).all()
            if (c.username, c.filename) not in blacklist
        ]
        item.selected_candidate_id = None
        if item.attempts >= s.max_attempts:
            transition(db, item, S.FAILED, error=f"Gave up after {item.attempts} download attempts. {reason}".strip(),
                       stage="download")
            return
        best = cands[0] if cands else None
        if best and best.score >= s.auto_threshold:
            item.selected_candidate_id = best.id
            add_history(db, item, f"Selected {best.username}: {best.filename} (score {best.score:.0f}); waiting for a download slot")
            publish_item(item)
            self.wake()
        elif best and best.score >= s.floor_threshold:
            transition(db, item, S.AWAITING_APPROVAL,
                       f"Best match scored {best.score:.0f} (auto-download needs {s.auto_threshold}); please review")
        elif after_failure:
            item.album_search_done = True
            transition(db, item, S.PENDING, "No further candidates; searching again")
        elif item.is_watch_retry:
            schedule_watch(item)
            transition(db, item, S.WATCHING, f"Still no match scoring ≥ {s.floor_threshold}; next check around "
                                             f"{item.next_retry_at:%H:%M} UTC")
        else:
            transition(db, item, S.UNAVAILABLE, f"No candidate scored ≥ {s.floor_threshold}")

    def candidate_failed(self, db: Session, item: Item, reason: str, *, blacklist: bool = False,
                         candidate_id: int | None = None) -> None:
        cid = candidate_id or item.selected_candidate_id
        cand = db.get(Candidate, cid) if cid else None
        if cand is not None:
            cand.tried = True
            if blacklist:
                exists = db.scalar(select(Blacklist).where(Blacklist.username == cand.username,
                                                           Blacklist.filename == cand.filename))
                if exists is None:
                    db.add(Blacklist(username=cand.username, filename=cand.filename, reason=reason))
        if item.state != S.MATCHING.value:
            transition(db, item, S.MATCHING, f"Attempt {item.attempts} failed: {reason}")
        self.decide(db, item, after_failure=True, reason=reason)

    # ------------------------------------------------------------ downloads
    async def _slskd_outage(self, exc: ServiceUnavailable) -> bool:
        """Decide whether a ServiceUnavailable from a per-peer call means slskd itself is down.

        slskd answers some request-specific failures (e.g. a peer refusing or being unreachable
        while enqueueing) with HTTP 500. Treating those as an outage would pause the whole queue
        and retry the same doomed request forever, so when slskd answered with an HTTP error we
        confirm with a health check before declaring it down.
        """
        if exc.status is None:  # timeout / connection error: slskd really is unreachable
            return True
        try:
            await asyncio.wait_for(self.ctx.slskd.check(), timeout=15)
        except (ServiceError, TimeoutError):
            return True
        return False

    async def _start_downloads(self) -> None:
        s = self.settings
        with session_scope() as db:
            active = db.scalar(select(func.count()).select_from(Item).where(Item.state == S.DOWNLOADING.value)) or 0
            slots = s.max_concurrent_downloads - active
            if slots <= 0:
                return
            rows = db.execute(
                select(Item.id, Candidate.id, Candidate.username, Candidate.filename, Candidate.size)
                .join(Candidate, Candidate.id == Item.selected_candidate_id)
                .where(Item.state == S.MATCHING.value)
                .order_by(Item.priority, Item.id)
                .limit(slots)
            ).all()
        for item_id, cand_id, username, filename, size in rows:
            try:
                await self.ctx.slskd.enqueue_download(username, filename, size)
                self.ctx.health.report_ok("slskd")
            except ServiceUnavailable as exc:
                if await self._slskd_outage(exc):
                    self.ctx.health.report_failure("slskd", exc)
                    return
                log.warning("slskd could not queue %s from %s: %s", filename, username, exc.message)
                with session_scope() as db:
                    item = db.get(Item, item_id)
                    if item and item.state == S.MATCHING.value:
                        item.attempts += 1
                        self.candidate_failed(db, item, f"slskd could not queue the download: {exc.message}",
                                              candidate_id=cand_id)
                continue
            except ServiceError as exc:
                with session_scope() as db:
                    item = db.get(Item, item_id)
                    if item and item.state == S.MATCHING.value:
                        item.attempts += 1
                        self.candidate_failed(db, item, f"slskd refused the download: {exc.message}", candidate_id=cand_id)
                continue
            cancel_after = False
            with session_scope() as db:
                item = db.get(Item, item_id)
                cand = db.get(Candidate, cand_id)
                if item is None or item.state != S.MATCHING.value or cand is None:
                    cancel_after = True
                else:
                    cand.tried = True
                    item.attempts += 1
                    item.source_format = (
                        f"{cand.extension.upper()}"
                        + (f" {cand.bitrate} kbps" if cand.bitrate else "")
                        + (f" {cand.bit_depth}-bit" if cand.bit_depth else "")
                    )
                    item.lossy_source = cand.extension.lower() not in ("flac", "wav", "alac", "aiff", "aif", "wv", "ape")
                    db.add(Download(item_id=item.id, candidate_id=cand.id, username=username, filename=filename,
                                    size=size, state="requested"))
                    transition(db, item, S.DOWNLOADING,
                               f"Downloading from {username}: {parse_filename(filename).basename} (attempt {item.attempts})")
            if cancel_after:
                await self._cancel_remote(username, filename)

    async def _cancel_remote(self, username: str, filename: str, transfer_id: str | None = None) -> None:
        try:
            if transfer_id is None:
                for t in await self.ctx.slskd.get_user_downloads(username):
                    if t.get("filename") == filename and not transfer_finished(t.get("state")):
                        transfer_id = t.get("id")
            if transfer_id:
                await self.ctx.slskd.cancel_download(username, transfer_id, remove=True)
        except ServiceError as exc:
            log.info("could not cancel transfer %s from %s: %s", filename, username, exc)

    def locate_download(self, filename: str, size: int, transfer: dict[str, Any] | None) -> Path | None:
        """Find a completed slskd download on our /downloads mount."""
        root = self.ctx.env.downloads_dir
        remote_root = self.settings.slskd_download_path
        if transfer:
            for key in ("localFilename", "localPath"):
                lp = transfer.get(key)
                if lp:
                    try:
                        p = map_remote_path(lp, remote_root, root) if remote_root else Path(lp)
                    except PathTraversalError:
                        p = None
                    if p and p.is_file():
                        return p
        parts = split_remote_path(filename)
        if not parts:
            return None
        base = parts[-1]
        guesses = []
        if len(parts) >= 2:
            guesses.append(f"{parts[-2]}/{base}")
        guesses.append(base)
        for g in guesses:
            try:
                p = safe_join(root, g)
            except PathTraversalError:
                continue
            if p.is_file():
                return p
        # slskd may de-duplicate names ("name_123456.flac"); look one level deep for size matches
        stem = base.rsplit(".", 1)[0]
        dirs = [root / parts[-2]] if len(parts) >= 2 else []
        dirs.append(root)
        for d in dirs:
            try:
                if not d.is_dir():
                    continue
                for p in d.iterdir():
                    if p.is_file() and p.name.startswith(stem) and (not size or p.stat().st_size == size):
                        return p
            except OSError:
                continue
        return None

    async def monitor_downloads(self) -> None:
        if not self.ctx.health.is_up("slskd"):
            return
        s = self.settings
        with session_scope() as db:
            rows = []
            for item in db.scalars(select(Item).where(Item.state == S.DOWNLOADING.value)).all():
                dl = db.scalar(select(Download).where(Download.item_id == item.id).order_by(Download.id.desc()).limit(1))
                if dl is None:
                    transition(db, item, S.PENDING, "Download record missing; searching again")
                    continue
                rows.append((item.id, dl.id, dl.username, dl.filename, dl.size, dl.created_at, dl.transfer_id))
        if not rows:
            return
        by_user: dict[str, list[dict[str, Any]]] = {}
        skip_users: set[str] = set()
        for username in {r[2] for r in rows}:
            try:
                by_user[username] = await self.ctx.slskd.get_user_downloads(username)
            except ServiceUnavailable as exc:
                if await self._slskd_outage(exc):
                    self.ctx.health.report_failure("slskd", exc)
                    return
                # one user's transfer list errored; keep monitoring everyone else
                log.warning("could not read transfers for %s: %s", username, exc.message)
                skip_users.add(username)
            except ServiceError as exc:
                log.warning("could not read transfers for %s: %s", username, exc)
                by_user[username] = []
        now = utcnow()
        to_cancel: list[tuple[str, str, str | None]] = []
        for item_id, dl_id, username, filename, size, created_at, transfer_id in rows:
            if username in skip_users:
                continue
            transfers = [t for t in by_user.get(username, []) if t.get("filename") == filename]
            t = None
            if transfer_id:
                t = next((x for x in transfers if x.get("id") == transfer_id), None)
            if t is None and transfers:
                t = transfers[-1]
            age = (now - created_at).total_seconds()
            if t is None:
                local = self.locate_download(filename, size, None)
                if local is not None:
                    self._download_succeeded(item_id, dl_id, local, "Completed (found on disk)")
                elif age > MISSING_TRANSFER_GRACE:
                    self._download_failed(item_id, dl_id, "transfer disappeared from slskd")
                continue
            state = t.get("state") or ""
            if transfer_succeeded(state):
                local = self.locate_download(filename, size, t)
                if local is not None:
                    self._locate_failures.pop(item_id, None)
                    self._download_succeeded(item_id, dl_id, local, state)
                else:
                    n = self._locate_failures.get(item_id, 0) + 1
                    self._locate_failures[item_id] = n
                    if n >= LOCATE_RETRIES:
                        self._locate_failures.pop(item_id, None)
                        with session_scope() as db:
                            item = db.get(Item, item_id)
                            if item and item.state == S.DOWNLOADING.value:
                                transition(
                                    db, item, S.FAILED, stage="download",
                                    error=("slskd finished the download but the file was not found under "
                                           f"{self.ctx.env.downloads_dir}. Check that slskd's downloads folder is "
                                           "mounted at /downloads, or set the path mapping in Settings."),
                                )
            elif transfer_failed(state) or (transfer_finished(state) and not transfer_succeeded(state)):
                self._download_failed(item_id, dl_id, f"transfer ended: {state}")
            else:
                pct = float(t.get("percentComplete") or 0.0)
                stalled = "Queued" in state and age > s.download_stall_minutes * 60
                with session_scope() as db:
                    item = db.get(Item, item_id)
                    dl = db.get(Download, dl_id)
                    if item is None or dl is None or item.state != S.DOWNLOADING.value:
                        continue
                    dl.transfer_id = t.get("id") or dl.transfer_id
                    dl.slskd_state = state
                    dl.state = "active"
                    if stalled:
                        to_cancel.append((username, filename, dl.transfer_id))
                        dl.state = "failed"
                        dl.finished_at = now
                        self.candidate_failed(db, item, f"queued at {username} for over {s.download_stall_minutes} min")
                        continue
                    item.progress = pct
                    last = self._last_published_progress.get(item_id, -100.0)
                    if abs(pct - last) >= 2 or ("Queued" in state) != (last < 0):
                        self._last_published_progress[item_id] = pct if "Queued" not in state else -1
                        item.note = "Queued at remote user" if "Queued" in state else None
                        publish_item(item)
        for username, filename, tid in to_cancel:
            await self._cancel_remote(username, filename, tid)

    def _download_succeeded(self, item_id: int, dl_id: int, local: Path, state: str) -> None:
        with session_scope() as db:
            item = db.get(Item, item_id)
            dl = db.get(Download, dl_id)
            if item is None or dl is None or item.state != S.DOWNLOADING.value:
                return
            dl.state = "done"
            dl.slskd_state = state
            dl.local_path = str(local)
            dl.finished_at = utcnow()
            item.note = None
            item.next_retry_at = None
            transition(db, item, S.PROCESSING, f"Downloaded to {local.name}")
        self._last_published_progress.pop(item_id, None)
        self.wake()

    def _download_failed(self, item_id: int, dl_id: int, reason: str) -> None:
        with session_scope() as db:
            item = db.get(Item, item_id)
            dl = db.get(Download, dl_id)
            if item is None or item.state != S.DOWNLOADING.value:
                return
            if dl is not None:
                dl.state = "failed"
                dl.finished_at = utcnow()
            self.candidate_failed(db, item, reason, candidate_id=dl.candidate_id if dl else None)
        self._last_published_progress.pop(item_id, None)

    # ----------------------------------------------------------- processing
    def _dispatch_processing(self) -> None:
        jobs = self.settings.transcode_jobs
        if len(self._processing) >= jobs:
            return
        from app.workers.processor import process_item

        with session_scope() as db:
            ids = db.scalars(
                select(Item.id)
                .where(Item.state == S.PROCESSING.value)
                .where((Item.next_retry_at.is_(None)) | (Item.next_retry_at <= utcnow()))
                .order_by(Item.priority, Item.id)
                .limit(jobs * 2)
            ).all()
        for item_id in ids:
            if len(self._processing) >= jobs:
                break
            if item_id in self._processing:
                continue
            self._processing.add(item_id)
            self.ctx.spawn(self._run_processing(process_item(self.ctx, item_id), item_id), name=f"process-{item_id}")

    async def _run_processing(self, coro: Any, item_id: int) -> None:
        try:
            await coro
        except Exception:
            log.exception("processing crashed for item %s", item_id, extra={"item_id": item_id})
            with session_scope() as db:
                item = db.get(Item, item_id)
                if item and item.state == S.PROCESSING.value:
                    transition(db, item, S.FAILED, error="internal error during processing", stage="processing")
        finally:
            self._processing.discard(item_id)
            self.wake()

    # ------------------------------------------------------------ user actions
    async def cancel_item(self, item_id: int) -> None:
        remote: tuple[str, str, str | None] | None = None
        with session_scope() as db:
            item = db.get(Item, item_id)
            if item is None:
                return
            if item.state == S.DOWNLOADING.value:
                dl = db.scalar(select(Download).where(Download.item_id == item.id).order_by(Download.id.desc()).limit(1))
                if dl is not None:
                    remote = (dl.username, dl.filename, dl.transfer_id)
                    dl.state = "failed"
                    dl.finished_at = utcnow()
            transition(db, item, S.CANCELLED, "Cancelled by user")
            item.selected_candidate_id = None
        if remote:
            await self._cancel_remote(*remote)

    def reset_for_retry(self, db: Session, item: Item, detail: str, *, force: bool = False) -> None:
        """Put an item back to PENDING with a fresh attempt budget."""
        item.attempts = 0
        item.album_search_done = True  # retries go straight to per-track search
        item.is_watch_retry = False
        item.next_retry_at = None
        item.watch_since = None
        item.selected_candidate_id = None
        item.prepared = False
        item.force_download = force
        item.note = None
        for c in db.scalars(select(Candidate).where(Candidate.item_id == item.id)).all():
            db.delete(c)
        transition(db, item, S.PENDING, detail)
        self.wake()

    def approve(self, db: Session, item: Item, candidate_id: int) -> None:
        cand = db.get(Candidate, candidate_id)
        if cand is None or cand.item_id != item.id:
            raise ValueError("candidate does not belong to this item")
        item.selected_candidate_id = cand.id
        transition(db, item, S.MATCHING, f"Approved {cand.username}: {parse_filename(cand.filename).basename} "
                                         f"(score {cand.score:.0f})")
        self.wake()

    def stale_cutoff(self) -> Any:
        return utcnow() - timedelta(days=7)
