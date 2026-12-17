"""Library paths, already-in-library detection, adoption, and playlist (.m3u8) bookkeeping."""

from __future__ import annotations

import os
import shutil
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import AppSettings
from app.core.logging import get_logger
from app.core.state_machine import LibraryStatus
from app.db.models import Item, LibraryTrack, Request, utcnow
from app.services import m3u8
from app.utils.normalize import AUDIO_EXTENSIONS, LOSSLESS_EXTENSIONS
from app.utils.paths import (
    PathTraversalError,
    TrackMeta,
    build_relative_path,
    relative_to_root,
    safe_join,
    sanitize_component,
)

log = get_logger("library")

# Extensions checked when predicting whether a track already exists.
KNOWN_EXTS = ("flac", "mp3", "m4a", "opus", "ogg", "wav", "aac", "wv", "aiff", "mka")


def item_meta(item: Item) -> TrackMeta:
    return TrackMeta(
        title=item.title,
        artists=list(item.artists or []),
        album=item.album,
        album_artist=item.album_artist,
        track_number=item.track_number,
        disc_number=item.disc_number,
        total_discs=item.total_discs,
        total_tracks=item.total_tracks,
        release_date=item.release_date,
    )


def relative_path_for(settings: AppSettings, item: Item, req: Request, ext: str) -> str:
    """Target path (relative to /music) for an item given its request's destination."""
    meta = item_meta(item)
    if req.destination_type == "playlist" and req.playlist_folder:
        folder = sanitize_component(req.playlist_folder, "Playlist")
        inner = build_relative_path(settings.playlist_pattern, meta, ext)
        return f"{folder}/{inner}"
    return build_relative_path(settings.folder_pattern, meta, ext)


def album_dir_for(abs_track: Path, item: Item) -> Path:
    """Album folder (parent of a 'Disc N' folder when present)."""
    parent = abs_track.parent
    if item.total_discs > 1 and parent.name == f"Disc {item.disc_number}":
        return parent.parent
    return parent


def _existing_with_any_ext(music_root: Path, rel_with_ext: str) -> Path | None:
    stem = rel_with_ext.rsplit(".", 1)[0]
    for ext in KNOWN_EXTS:
        try:
            p = safe_join(music_root, f"{stem}.{ext}")
        except PathTraversalError:
            return None
        if p.is_file():
            return p
    return None


def lookup_by_spotify_id(session: Session, music_root: Path, spotify_id: str) -> tuple[LibraryTrack, Path] | None:
    lt = session.scalar(select(LibraryTrack).where(LibraryTrack.spotify_track_id == spotify_id))
    if lt is None:
        return None
    try:
        p = safe_join(music_root, lt.path)
    except PathTraversalError:
        return None
    if p.is_file():
        if lt.status != LibraryStatus.PRESENT.value:
            lt.status = LibraryStatus.PRESENT.value
            lt.missing_since = None
        return lt, p
    return None


def find_existing(
    session: Session, settings: AppSettings, music_root: Path, item: Item, req: Request
) -> tuple[LibraryTrack | None, Path] | None:
    """(1) Spotify track ID in DB; (2) predicted path from the organization pattern(s).

    Returns (library_track_or_None, absolute_path). A None library track means the
    file exists on disk but Groovarr does not know it yet (it will be adopted).
    """
    hit = lookup_by_spotify_id(session, music_root, item.spotify_track_id)
    if hit:
        return hit
    candidates = [build_relative_path(settings.folder_pattern, item_meta(item), "flac")]
    if req.destination_type == "playlist" and req.playlist_folder:
        candidates.insert(0, relative_path_for(settings, item, req, "flac"))
    for rel in candidates:
        p = _existing_with_any_ext(music_root, rel)
        if p is not None:
            # Don't adopt a file that already belongs to a different Spotify track
            owner = session.scalar(select(LibraryTrack).where(LibraryTrack.path == relative_to_root(music_root, p)))
            if owner is not None and owner.spotify_track_id != item.spotify_track_id:
                continue
            return owner, p
    return None


def upsert_library_track(
    session: Session,
    music_root: Path,
    item: Item,
    abs_path: Path,
    *,
    fmt: str | None,
    bitrate: int | None,
    lossy_source: bool,
    adopted: bool = False,
    lyrics_status: str | None = None,
) -> LibraryTrack:
    rel = relative_to_root(music_root, abs_path)
    lt = session.scalar(select(LibraryTrack).where(LibraryTrack.spotify_track_id == item.spotify_track_id))
    if lt is None:
        lt = LibraryTrack(spotify_track_id=item.spotify_track_id, path=rel, extra_paths=[])
        session.add(lt)
    lt.path = rel
    lt.spotify_album_id = item.spotify_album_id
    lt.title = item.title
    lt.artist = ", ".join(item.artists or [])
    lt.album = item.album
    lt.album_artist = item.album_artist
    lt.duration_ms = item.duration_ms
    lt.format = fmt or abs_path.suffix.lstrip(".").lower()
    lt.bitrate = bitrate
    lt.lossy_source = lossy_source
    lt.status = LibraryStatus.PRESENT.value
    lt.missing_since = None
    lt.adopted = adopted
    if lyrics_status is not None:
        lt.lyrics_status = lyrics_status
        lt.lyrics_checked_at = utcnow()
        lt.lyrics_next_check = next_lyrics_check(lt.added_at or utcnow(), lyrics_status)
    elif lt.lyrics_next_check is None:
        lt.lyrics_next_check = utcnow()
    session.flush()
    item.library_track_id = lt.id
    return lt


# Quality order used to decide whether new lyrics are an improvement.
LYRICS_RANK = {"missing": 0, "plain": 1, "instrumental": 2, "synced": 3, "enhanced": 4}


def next_lyrics_check(added_at, status: str, now=None):  # type: ignore[no-untyped-def]
    """Daily for 2 weeks after adding, then weekly until ~2 months, then monthly. Never gives up.

    Synced (line- or word-level) lyrics and instrumentals need no further checks.
    """
    now = now or utcnow()
    if status in ("synced", "enhanced", "instrumental"):
        return None
    age = now - added_at
    if age < timedelta(days=14):
        return now + timedelta(days=1)
    if age < timedelta(days=60):
        return now + timedelta(days=7)
    return now + timedelta(days=30)


def link_or_copy(src: Path, dest: Path) -> str:
    """Hardlink ``src`` to ``dest``; fall back to a real copy across filesystems."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        return "exists"
    try:
        os.link(src, dest)
        return "hardlink"
    except OSError:
        shutil.copy2(src, dest)
        return "copy"


def add_to_m3u8(session: Session, music_root: Path, item: Item, req: Request, track_path: Path) -> bool:
    """Append ``track_path`` to the request's playlist, keeping Spotify order among siblings."""
    if not req.m3u8_name:
        return False
    siblings = session.scalars(
        select(Item).where(Item.request_id == req.id, Item.id != item.id, Item.library_track_id.is_not(None))
    ).all()
    preds: list[Path] = []
    succs: list[Path] = []
    for sib in siblings:
        lt = session.get(LibraryTrack, sib.library_track_id)
        if lt is None:
            continue
        p = entry_path_for(music_root, lt, req)
        (preds if sib.position < item.position else succs).append(p)
    duration = int(round((item.duration_ms or 0) / 1000))
    title = f"{', '.join(item.artists or [])} - {item.title}"
    try:
        return m3u8.add_track(music_root, req.m3u8_name, track_path, duration, title, preds, succs)
    except (OSError, PathTraversalError) as exc:
        log.warning("could not update playlist %s: %s", req.m3u8_name, exc, extra={"item_id": item.id})
        return False


def entry_path_for(music_root: Path, lt: LibraryTrack, req: Request) -> Path:
    """Prefer the copy inside the request's playlist folder, else the primary file."""
    if req.destination_type == "playlist" and req.playlist_folder:
        folder = sanitize_component(req.playlist_folder, "Playlist") + "/"
        for extra in lt.extra_paths or []:
            if str(extra).startswith(folder):
                return safe_join(music_root, extra)
    return safe_join(music_root, lt.path)


def complete_existing(
    session: Session,
    settings: AppSettings,
    music_root: Path,
    item: Item,
    req: Request,
    lt: LibraryTrack | None,
    path: Path,
) -> tuple[LibraryTrack, str]:
    """Bookkeeping for a track that is already in the library. Returns (track, user note)."""
    if lt is None:
        ext = path.suffix.lstrip(".").lower()
        lt = upsert_library_track(
            session, music_root, item, path, fmt=ext, bitrate=None,
            lossy_source=ext not in LOSSLESS_EXTENSIONS, adopted=True,
        )
        note = f"Already in library (found at {lt.path}); adopted"
    else:
        item.library_track_id = lt.id
        note = f"Already in library at {lt.path}"
    final_path = path
    if req.destination_type == "playlist" and req.playlist_folder:
        folder = sanitize_component(req.playlist_folder, "Playlist") + "/"
        if not lt.path.startswith(folder):
            if req.copy_into_folder:
                rel = relative_path_for(settings, item, req, path.suffix.lstrip("."))
                dest = safe_join(music_root, rel)
                how = link_or_copy(path, dest)
                extra = list(lt.extra_paths or [])
                if rel not in extra:
                    extra.append(rel)
                lt.extra_paths = extra
                final_path = dest
                note += f"; {'hardlinked' if how == 'hardlink' else 'copied'} into {req.playlist_folder}/"
            elif req.m3u8_name:
                note += "; added to playlist file only (one physical copy kept)"
            else:
                note += "; not copied into the playlist folder (enable 'Copy into folder' to link it there)"
    if req.m3u8_name:
        add_to_m3u8(session, music_root, item, req, final_path)
    return lt, note


def is_audio_file(p: Path) -> bool:
    return p.suffix.lower().lstrip(".") in AUDIO_EXTENSIONS
