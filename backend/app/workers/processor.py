"""Post-download pipeline: validate -> organize -> transcode -> tag -> lyrics -> ReplayGain -> move -> cleanup."""

from __future__ import annotations

import asyncio
import os
import shutil
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from app.core.logging import get_logger
from app.core.state_machine import ItemState
from app.db.models import Download, Item, LibraryTrack, Request, utcnow
from app.db.session import session_scope
from app.services import library
from app.services.audio import AudioError, AudioInfo, decode_check, probe, spectral_cutoff
from app.services.enhanced_lrc import embed_text, write_sidecar
from app.services.errors import ServiceError, ServiceUnavailable
from app.services.lrclib import Lyrics
from app.services.queue import add_history, transition
from app.services.replaygain import apply_replaygain
from app.services.tagging import TagData, TaggingError, write_tags
from app.services.transcode import PRESETS, execute, plan_transcode
from app.utils.paths import PathTraversalError, ensure_within, relative_to_root, safe_join, sanitize_component

if TYPE_CHECKING:
    from app.core.context import AppContext

log = get_logger("processor")
S = ItemState


class ValidationFailure(Exception):
    """The downloaded file is bad: blacklist the source and try the next candidate."""


class StageError(Exception):
    def __init__(self, stage: str, message: str) -> None:
        super().__init__(message)
        self.stage = stage
        self.message = message


class Aborted(Exception):
    """The item left PROCESSING (e.g. cancelled) while we were working."""


class Deferred(Exception):
    """A dependency (e.g. Spotify) is down; retry processing later without failing."""


async def fetch_cover(ctx: AppContext, album_id: str | None, url: str | None) -> bytes | None:
    if not url:
        return None
    cache_dir = ctx.env.cache_dir / "covers"
    cache_dir.mkdir(parents=True, exist_ok=True)
    key = sanitize_component(album_id or str(abs(hash(url))), "cover")
    path = cache_dir / f"{key}.img"
    if path.exists() and path.stat().st_size > 0:
        return path.read_bytes()
    if ctx.env.mock_services and "picsum.photos" in url:
        data = await _mock_cover(path.with_suffix(".jpg"))
    else:
        try:
            r = await ctx.http.get(url)
            if r.status_code != 200 or not r.content:
                return None
            data = r.content
        except Exception as exc:  # noqa: BLE001
            log.warning("cover download failed: %s", exc)
            return None
    path.write_bytes(data)
    return data


async def _mock_cover(tmp: Path) -> bytes:
    """A generated JPEG (or PNG without ffmpeg) so mock mode needs no network."""
    import struct
    import zlib

    from app.services.audio import run

    try:
        code, _o, _e = await run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i",
                                  "gradients=s=500x500:c0=purple:c1=orange", "-frames:v", "1", str(tmp)], timeout=30)
        if code == 0 and tmp.exists():
            data = tmp.read_bytes()
            tmp.unlink(missing_ok=True)
            return data
    except (OSError, AudioError):
        pass
    w = h = 64
    rows = b"".join(b"\x00" + b"".join(bytes([(x * 4) % 256, (y * 4) % 256, 160]) for x in range(w)) for y in range(h))

    def chunk(t: bytes, d: bytes) -> bytes:
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


async def lookup_lyrics(
    ctx: AppContext, artist: str, title: str, album: str, duration_ms: int, isrc: str | None = None
) -> Lyrics | None:
    try:
        ly = await ctx.lyrics.lookup(artist, title, album, int(round(duration_ms / 1000)), isrc)
        if ly is not None and ly.enhanced and not ctx.settings.current.lyrics_word_sync:
            ly = replace(ly, enhanced=None)
        return ly
    except ServiceError as exc:
        log.info("lyrics lookup failed: %s", exc)
        return None
    except Exception as exc:  # noqa: BLE001
        log.warning("lyrics lookup error: %s", exc)
        return None


async def _validate(ctx: AppContext, src: Path, duration_ms: int) -> AudioInfo:
    s = ctx.settings.current
    try:
        info = await probe(src)
        await decode_check(src)
    except AudioError as exc:
        raise ValidationFailure(str(exc)) from exc
    expected = duration_ms / 1000.0
    if expected and info.duration and abs(info.duration - expected) > s.duration_tolerance:
        raise ValidationFailure(
            f"duration {info.duration:.0f}s differs from Spotify's {expected:.0f}s by more than {s.duration_tolerance}s"
        )
    if info.lossless and s.spectral_check:
        cutoff = await spectral_cutoff(src, info.duration, info.sample_rate)
        if cutoff is not None and cutoff < s.spectral_cutoff_khz * 1000:
            raise ValidationFailure(f"suspected fake lossless: spectrum cut off at {cutoff / 1000:.1f} kHz")
    return info


async def process_item(ctx: AppContext, item_id: int) -> None:
    s = ctx.settings.current
    env = ctx.env
    with session_scope() as db:
        item = db.get(Item, item_id)
        if item is None or item.state != S.PROCESSING.value:
            return
        req = db.get(Request, item.request_id)
        dl = db.scalar(select(Download).where(Download.item_id == item.id, Download.state == "done")
                       .order_by(Download.id.desc()).limit(1))
        snap = {c.key: getattr(item, c.key) for c in Item.__table__.columns}
        req_snap = {c.key: getattr(req, c.key) for c in Request.__table__.columns} if req else {}
        src = Path(dl.local_path) if dl and dl.local_path else None
        dl_id = dl.id if dl else None
        cand_id = dl.candidate_id if dl else None
        old_lt = db.get(LibraryTrack, item.library_track_id) if item.library_track_id else None
        if old_lt is None:
            old_lt = db.scalar(select(LibraryTrack).where(LibraryTrack.spotify_track_id == item.spotify_track_id))
        old_rel = old_lt.path if old_lt else None

    if src is None or not src.is_file():
        with session_scope() as db:
            item = db.get(Item, item_id)
            if item and item.state == S.PROCESSING.value:
                transition(db, item, S.PENDING, "Downloaded file is gone; searching again")
        return

    work = env.tmp_dir / f"item-{item_id}"
    stage = "validate"
    try:
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True, exist_ok=True)
        try:
            ensure_within(env.downloads_dir, src)
        except PathTraversalError as exc:
            raise StageError("validate", f"refusing to process a file outside /downloads: {exc}") from exc

        info = await _validate(ctx, src, snap["duration_ms"])
        _note(item_id, f"Validated: {info.codec} {info.bitrate or '?'} kbps, {info.duration:.0f}s"
                       + (", lossless" if info.lossless else ", lossy source"))

        # --- transcode
        stage = "transcode"
        plan = plan_transcode(info, src.suffix.lstrip("."), s.library_format, s.skip_if_matching,
                              s.custom_ffmpeg_args, s.custom_extension)
        tmp_out = work / f"track.{plan.ext}"
        await execute(plan, src, tmp_out)
        out_info = await probe(tmp_out)
        _note(item_id, f"{'Copied' if plan.action == 'copy' else 'Transcoded'} to {plan.ext.upper()}"
                       + (f" {plan.bitrate} kbps" if plan.bitrate else "") + (f" ({plan.note})" if plan.note else ""))

        # --- metadata
        stage = "tag"
        try:
            isrc = snap["isrc"]
            if not isrc:
                isrc = (await ctx.spotify.track(snap["spotify_track_id"])).get("isrc")
            artist_ids = snap["artist_ids"] or []
            album_artist_id = None
            if snap["spotify_album_id"]:
                alb = await ctx.spotify.album(snap["spotify_album_id"])
                album_artist_id = (alb.get("artists") or [{}])[0].get("id")
            genres = await ctx.spotify.genres_for(album_artist_id or (artist_ids[0] if artist_ids else None))
        except ServiceUnavailable as exc:
            ctx.health.report_failure("spotify", exc)
            raise Deferred("Spotify unavailable; tagging will resume automatically") from exc
        except ServiceError:
            genres, isrc = [], snap["isrc"]
        cover = await fetch_cover(ctx, snap["spotify_album_id"], snap["image_url"])
        ly: Lyrics | None = None
        if s.lyrics_mode != "off":
            ly = await lookup_lyrics(ctx, (snap["artists"] or [snap["album_artist"]])[0], snap["title"],
                                     snap["album"], snap["duration_ms"], isrc)
        tags = TagData(
            title=snap["title"], artists=list(snap["artists"] or []), album=snap["album"],
            album_artist=snap["album_artist"], track_number=snap["track_number"], total_tracks=snap["total_tracks"],
            disc_number=snap["disc_number"], total_discs=snap["total_discs"], release_date=snap["release_date"],
            genres=genres, isrc=isrc, spotify_track_id=snap["spotify_track_id"],
            spotify_album_id=snap["spotify_album_id"],
        )
        embed = embed_text(ly, s.lyrics_mode, s.lyrics_word_sync) if s.lyrics_mode in ("embed", "both") else None
        try:
            await asyncio.to_thread(write_tags, tmp_out, tags, cover, embed)
        except TaggingError as exc:
            raise StageError("tag", str(exc)) from exc

        # --- replaygain
        if s.replaygain_enabled:
            stage = "replaygain"
            try:
                await apply_replaygain(tmp_out, s.replaygain_target)
            except AudioError as exc:
                log.warning("ReplayGain skipped for item %s: %s", item_id, exc, extra={"item_id": item_id})
                _note(item_id, f"ReplayGain skipped: {exc}")

        # --- organize / move
        stage = "organize"
        with session_scope() as db:
            item = db.get(Item, item_id)
            if item is None or item.state != S.PROCESSING.value:
                raise Aborted
            req = db.get(Request, item.request_id)
            assert req is not None
            rel = library.relative_path_for(s, item, req, plan.ext)
        dest = safe_join(env.music_dir, rel)
        if old_rel:
            old_abs = safe_join(env.music_dir, old_rel)
            if old_abs != dest and old_abs.exists() and old_abs.suffix != dest.suffix:
                # upgrade to a different format: replace the old file
                old_abs.unlink(missing_ok=True)
                old_abs.with_suffix(".lrc").unlink(missing_ok=True)
                old_abs.with_suffix(".elrc").unlink(missing_ok=True)
        dest.parent.mkdir(parents=True, exist_ok=True)
        staging = dest.with_name(f".{dest.name}.groovarr-tmp")
        shutil.copyfile(tmp_out, staging)
        os.replace(staging, dest)
        sidecar: Path | None = None
        if ly and s.lyrics_mode in ("sidecar", "both"):
            sidecar = write_sidecar(dest, ly, s.lyrics_word_sync)
        if cover and req_snap.get("destination_type") != "playlist":
            album_dir = library.album_dir_for(dest, item)
            cover_file = album_dir / ("cover.png" if cover[:4] == b"\x89PNG" else "cover.jpg")
            if not cover_file.exists():
                cover_file.write_bytes(cover)

        # --- originals
        stage = "cleanup"
        archived = None
        if s.archive_originals and info.lossless and env.originals_dir.is_dir():
            arch_rel = library.relative_path_for(s, item, req, src.suffix.lstrip("."))
            arch = safe_join(env.originals_dir, arch_rel)
            arch.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), arch)
            archived = arch
        elif s.delete_originals:
            src.unlink(missing_ok=True)
        _remove_empty_parent(src.parent, env.downloads_dir)

        # --- bookkeeping
        with session_scope() as db:
            item = db.get(Item, item_id)
            req = db.get(Request, item.request_id) if item else None
            if item is None or req is None:
                return
            lt = library.upsert_library_track(
                db, env.music_dir, item, dest, fmt=plan.ext, bitrate=out_info.bitrate,
                lossy_source=not info.lossless, lyrics_status=(ly.status if ly else "missing"),
            )
            lt.added_at = lt.added_at or utcnow()
            item.lossy_source = not info.lossless
            item.source_format = f"{info.codec.upper()}" + (f" {info.bitrate} kbps" if info.bitrate and not info.lossless else "")
            dlrow = db.get(Download, dl_id) if dl_id else None
            if dlrow is not None:
                dlrow.state = "cleaned"
            added = library.add_to_m3u8(db, env.music_dir, item, req, dest) if req.m3u8_name else False
            parts = [f"Saved to {relative_to_root(env.music_dir, dest)}"]
            if ly:
                parts.append(f"lyrics: {ly.status}" + (f" ({sidecar.suffix})" if sidecar else ""))
            if archived:
                parts.append("original archived")
            if added:
                parts.append(f"added to {req.m3u8_name}.m3u8")
            item.note = None
            item.force_download = False
            if item.state != S.PROCESSING.value:
                return
            transition(db, item, S.COMPLETED, "; ".join(parts))
        if ctx.scans is not None:
            ctx.scans.notify()
    except Aborted:
        log.info("processing of item %s aborted (cancelled)", item_id, extra={"item_id": item_id})
    except ValidationFailure as exc:
        log.warning("validation failed for item %s: %s", item_id, exc, extra={"item_id": item_id})
        src.unlink(missing_ok=True)
        _remove_empty_parent(src.parent, env.downloads_dir)
        with session_scope() as db:
            item = db.get(Item, item_id)
            if item and item.state == S.PROCESSING.value and ctx.engine is not None:
                ctx.engine.candidate_failed(db, item, f"validation failed: {exc}", blacklist=True, candidate_id=cand_id)
    except Deferred as exc:
        with session_scope() as db:
            item = db.get(Item, item_id)
            if item and item.state == S.PROCESSING.value:
                item.next_retry_at = utcnow() + timedelta(minutes=2)
                if item.note != str(exc):
                    item.note = str(exc)
                    add_history(db, item, str(exc))
    except StageError as exc:
        _fail(item_id, exc.stage, exc.message)
    except (AudioError, OSError, PathTraversalError) as exc:
        _fail(item_id, stage, str(exc))
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _note(item_id: int, text: str) -> None:
    with session_scope() as db:
        item = db.get(Item, item_id)
        if item is not None:
            add_history(db, item, text)


def _fail(item_id: int, stage: str, message: str) -> None:
    log.error("processing failed at %s for item %s: %s", stage, item_id, message, extra={"item_id": item_id})
    with session_scope() as db:
        item = db.get(Item, item_id)
        if item and item.state == S.PROCESSING.value:
            transition(db, item, S.FAILED, error=message, stage=stage)


def _remove_empty_parent(directory: Path, root: Path) -> None:
    """Remove the (now empty) per-folder directory slskd created, never the root itself."""
    try:
        d = directory.resolve()
        r = root.resolve()
        if d != r and r in d.parents and d.is_dir() and not any(d.iterdir()):
            d.rmdir()
    except OSError:
        pass


async def retag_existing(ctx: AppContext, item_id: int, path: Path) -> None:
    """Optionally re-tag an adopted library file with Spotify metadata (no transcode)."""
    with session_scope() as db:
        item = db.get(Item, item_id)
        if item is None:
            return
        snap: dict[str, Any] = {c.key: getattr(item, c.key) for c in Item.__table__.columns}
    try:
        ensure_within(ctx.env.music_dir, path)
        genres = await ctx.spotify.genres_for((snap["artist_ids"] or [None])[0])
        cover = await fetch_cover(ctx, snap["spotify_album_id"], snap["image_url"])
        tags = TagData(
            title=snap["title"], artists=list(snap["artists"] or []), album=snap["album"],
            album_artist=snap["album_artist"], track_number=snap["track_number"], total_tracks=snap["total_tracks"],
            disc_number=snap["disc_number"], total_discs=snap["total_discs"], release_date=snap["release_date"],
            genres=genres, isrc=snap["isrc"], spotify_track_id=snap["spotify_track_id"],
            spotify_album_id=snap["spotify_album_id"],
        )
        await asyncio.to_thread(write_tags, path, tags, cover, None)
        _note(item_id, "Re-tagged existing file with Spotify metadata")
    except Exception as exc:  # noqa: BLE001
        log.warning("re-tag failed for %s: %s", path, exc, extra={"item_id": item_id})


def preset_label(key: str) -> str:
    return PRESETS[key].label if key in PRESETS else key
