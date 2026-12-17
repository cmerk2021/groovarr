"""File browser for the music library: listing, disk usage, viewers, and deletion.

Every path handled here is relative to the music root and is validated with
``safe_join`` plus a symlink-resolving containment check before it is touched.
"""

from __future__ import annotations

import asyncio
import base64
import os
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.db.models import Item, LibraryTrack, Request
from app.services import m3u8
from app.utils.normalize import AUDIO_EXTENSIONS
from app.utils.paths import PathTraversalError, ensure_within, safe_join, sanitize_component

log = get_logger("files")

LYRICS_EXTS = frozenset({"lrc", "elrc"})
IMAGE_EXTS = frozenset({"jpg", "jpeg", "png", "webp", "gif", "bmp"})
PLAYLIST_EXTS = frozenset({"m3u8", "m3u"})
TEXT_EXTS = frozenset({"txt", "nfo", "cue", "log", "md", "json"}) | LYRICS_EXTS | PLAYLIST_EXTS
IMAGE_MIME = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp",
              "gif": "image/gif", "bmp": "image/bmp"}
MAX_TEXT_BYTES = 1_000_000
MAX_TAG_VALUE = 500

_DISC_RE = re.compile(r"^(disc|disk|cd)\s*\d+\b", re.IGNORECASE)


class FileBrowserError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


# --------------------------------------------------------------------------- paths


def normalize_rel(rel: str | None) -> str:
    return (rel or "").replace("\\", "/").strip().strip("/")


def resolve(root: Path, rel: str | None, *, follow: bool = True) -> tuple[Path, str]:
    """Return (absolute path, canonical relative path) for ``rel`` under ``root``.

    With ``follow`` the fully resolved target (symlinks included) must stay inside the
    root. Without it only the parent directory is resolved, so a symlink itself can be
    deleted even when it points elsewhere.
    """
    root_abs = Path(os.path.abspath(root))
    rel = normalize_rel(rel)
    try:
        p = safe_join(root_abs, rel) if rel else root_abs
        if follow:
            ensure_within(root_abs, p)
        elif p != root_abs:
            ensure_within(root_abs, p.parent)
    except PathTraversalError as exc:
        raise FileBrowserError("path is outside the music library", 400) from exc
    canon = "" if p == root_abs else PurePosixPath(p.relative_to(root_abs)).as_posix()
    return p, canon


def _ext(name: str) -> str:
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def file_kind(name: str) -> str:
    ext = _ext(name)
    if ext in AUDIO_EXTENSIONS:
        return "audio"
    if ext in LYRICS_EXTS:
        return "lyrics"
    if ext in IMAGE_EXTS:
        return "image"
    if ext in PLAYLIST_EXTS:
        return "playlist"
    if ext in TEXT_EXTS:
        return "text"
    return "other"


def dir_kind(rel: str, playlist_folders: set[str]) -> str:
    parts = rel.split("/")
    if _DISC_RE.match(parts[-1]):
        return "disc"
    if len(parts) == 1:
        return "playlist" if parts[0] in playlist_folders else "artist"
    if len(parts) == 2 and parts[0] not in playlist_folders:
        return "album"
    return "folder"


def playlist_folders(db: Session) -> set[str]:
    names = db.scalars(select(Request.playlist_folder).where(Request.playlist_folder.is_not(None)).distinct())
    return {sanitize_component(n, "Playlist") for n in names if n}


def _under(path: str, target: str) -> bool:
    return path == target or path.startswith(target + "/")


# --------------------------------------------------------------------------- usage


@dataclass
class UsageSnapshot:
    root: str
    dirs: dict[str, list[int]] = field(default_factory=dict)  # rel -> [bytes, files] (recursive)
    total_bytes: int = 0  # hardlinks counted once
    total_files: int = 0
    scanned_at: float = 0.0
    duration: float = 0.0


def scan_tree(root: Path) -> UsageSnapshot:
    """Walk the library once and total size/file counts for every directory."""
    started = time.monotonic()
    snap = UsageSnapshot(root=str(root))
    own: dict[str, list[int]] = {"": [0, 0]}
    seen_inodes: set[tuple[int, int]] = set()
    stack: list[tuple[Path, str]] = [(root, "")]
    while stack:
        path, rel = stack.pop()
        try:
            it = os.scandir(path)
        except OSError:
            continue
        with it:
            for e in it:
                child = f"{rel}/{e.name}" if rel else e.name
                try:
                    if e.is_dir(follow_symlinks=False):
                        own[child] = [0, 0]
                        stack.append((Path(e.path), child))
                        continue
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    continue
                own[rel][0] += st.st_size
                own[rel][1] += 1
                snap.total_files += 1
                if st.st_nlink > 1:
                    key = (st.st_dev, st.st_ino)
                    if key in seen_inodes:
                        continue
                    seen_inodes.add(key)
                snap.total_bytes += st.st_size
    # roll each directory's own totals up into its ancestors
    totals = {k: [0, 0] for k in own}
    for rel, (b, n) in own.items():
        parts = rel.split("/") if rel else []
        for i in range(len(parts) + 1):
            t = totals["/".join(parts[:i])]
            t[0] += b
            t[1] += n
    snap.dirs = totals
    snap.scanned_at = time.time()
    snap.duration = round(time.monotonic() - started, 3)
    return snap


class UsageCache:
    """Caches one library walk; rescanned after ``ttl`` seconds or when invalidated."""

    def __init__(self, ttl: float = 120.0) -> None:
        self.ttl = ttl
        self._snap: UsageSnapshot | None = None
        self._lock: asyncio.Lock | None = None
        self._lock_loop: asyncio.AbstractEventLoop | None = None

    def invalidate(self) -> None:
        self._snap = None

    async def get(self, root: Path, refresh: bool = False) -> UsageSnapshot:
        loop = asyncio.get_running_loop()
        if self._lock is None or self._lock_loop is not loop:
            self._lock, self._lock_loop = asyncio.Lock(), loop
        async with self._lock:
            s = self._snap
            if refresh or s is None or s.root != str(root) or time.time() - s.scanned_at > self.ttl:
                self._snap = await asyncio.to_thread(scan_tree, root)
            assert self._snap is not None
            return self._snap


usage_cache = UsageCache()


def disk_info(root: Path) -> dict[str, Any] | None:
    try:
        u = shutil.disk_usage(root)
    except OSError:
        return None
    return {"total": u.total, "used": u.used, "free": u.free,
            "percent_used": round(u.used / u.total * 100, 1) if u.total else 0.0}


def usage_children(snap: UsageSnapshot, rel: str, folders: set[str]) -> list[dict[str, Any]]:
    depth = rel.count("/") + 1 if rel else 0
    out = []
    for k, (b, n) in snap.dirs.items():
        if not k or k.count("/") != depth or (rel and not k.startswith(rel + "/")):
            continue
        out.append({"path": k, "name": k.rsplit("/", 1)[-1], "kind": dir_kind(k, folders), "bytes": b, "files": n})
    out.sort(key=lambda d: d["bytes"], reverse=True)
    return out


# --------------------------------------------------------------------------- listing


def _natural_key(name: str) -> list[Any]:
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", name.casefold())]


def list_dir(root: Path, rel: str, snap: UsageSnapshot | None, folders: set[str]) -> list[dict[str, Any]]:
    path, rel = resolve(root, rel)
    if not path.is_dir():
        raise FileBrowserError("not a folder", 404 if not path.exists() else 400)
    entries: list[dict[str, Any]] = []
    with os.scandir(path) as it:
        for e in it:
            child = f"{rel}/{e.name}" if rel else e.name
            try:
                is_link = e.is_symlink()
                is_dir = not is_link and e.is_dir(follow_symlinks=False)
                st = e.stat(follow_symlinks=False)
            except OSError:
                continue
            if is_dir:
                b, n = (snap.dirs.get(child) if snap else None) or [None, None]
                entries.append({"name": e.name, "path": child, "type": "dir", "kind": dir_kind(child, folders),
                                "size": b, "files": n, "mtime": st.st_mtime})
            else:
                entries.append({"name": e.name, "path": child, "type": "file",
                                "kind": "other" if is_link else file_kind(e.name),
                                "size": st.st_size, "files": None, "mtime": st.st_mtime})
    entries.sort(key=lambda d: (d["type"] != "dir", _natural_key(d["name"])))
    return entries


def library_refs(db: Session, paths: list[str]) -> dict[str, dict[str, Any]]:
    """Library records for the given relative file paths (primary or hardlinked copies)."""
    if not paths:
        return {}
    wanted = set(paths)
    out: dict[str, dict[str, Any]] = {}

    def ref(lt: LibraryTrack, primary: bool) -> dict[str, Any]:
        return {"id": lt.id, "status": lt.status, "title": lt.title, "artist": lt.artist,
                "spotify_track_id": lt.spotify_track_id, "primary": primary}

    for i in range(0, len(paths), 500):
        for lt in db.scalars(select(LibraryTrack).where(LibraryTrack.path.in_(paths[i:i + 500]))):
            out[lt.path] = ref(lt, True)
    for lt in db.scalars(select(LibraryTrack).where(LibraryTrack.extra_paths != [])):
        for p in lt.extra_paths or []:
            if p in wanted and p not in out:
                out[p] = ref(lt, False)
    return out


# --------------------------------------------------------------------------- viewers


def read_text(root: Path, rel: str) -> dict[str, Any]:
    path, rel = resolve(root, rel)
    if not path.is_file():
        raise FileBrowserError("file not found", 404)
    if file_kind(path.name) not in ("lyrics", "playlist", "text"):
        raise FileBrowserError("not a text file")
    size = path.stat().st_size
    with path.open("rb") as fh:
        raw = fh.read(MAX_TEXT_BYTES)
    return {"path": rel, "name": path.name, "size": size, "truncated": size > MAX_TEXT_BYTES,
            "content": raw.decode("utf-8", errors="replace").lstrip("﻿")}


def image_path(root: Path, rel: str) -> tuple[Path, str]:
    path, _ = resolve(root, rel)
    if not path.is_file():
        raise FileBrowserError("file not found", 404)
    ext = _ext(path.name)
    if ext not in IMAGE_EXTS:
        raise FileBrowserError("not an image")
    return path, IMAGE_MIME[ext]


_ID3_NAMES = {
    "TIT2": "Title", "TPE1": "Artist", "TALB": "Album", "TPE2": "Album artist", "TRCK": "Track",
    "TPOS": "Disc", "TDRC": "Date", "TDOR": "Original date", "TCON": "Genre", "TSRC": "ISRC",
    "TCOM": "Composer", "TPUB": "Label", "TCOP": "Copyright", "TBPM": "BPM", "TENC": "Encoded by",
    "TSSE": "Encoder", "COMM": "Comment",
}
_MP4_NAMES = {
    "\xa9nam": "Title", "\xa9ART": "Artist", "\xa9alb": "Album", "aART": "Album artist", "trkn": "Track",
    "disk": "Disc", "\xa9day": "Date", "\xa9gen": "Genre", "\xa9wrt": "Composer", "\xa9too": "Encoder",
    "\xa9cmt": "Comment", "cprt": "Copyright", "tmpo": "BPM",
}


def _clip(v: str) -> str:
    return v if len(v) <= MAX_TAG_VALUE else v[:MAX_TAG_VALUE] + "…"


def _val(v: Any) -> str:
    if isinstance(v, bytes):
        return v.decode("utf-8", errors="replace")
    if isinstance(v, tuple):
        return "/".join(str(x) for x in v if x)
    return str(v)


def read_tags(path: Path) -> dict[str, Any]:
    """Tags, stream info, embedded picture count and embedded lyrics via mutagen."""
    from mutagen import File as MutagenFile
    from mutagen.id3 import ID3
    from mutagen.mp4 import MP4Tags

    out: dict[str, Any] = {"tags": [], "pictures": 0, "lyrics": None, "info": {}, "error": None}
    try:
        f = MutagenFile(str(path))
    except Exception as exc:  # noqa: BLE001 - mutagen raises many types
        out["error"] = f"could not read tags: {exc}"
        return out
    if f is None:
        out["error"] = "unsupported or unrecognised audio file"
        return out
    info = getattr(f, "info", None)
    if info is not None:
        out["info"] = {
            "duration": round(getattr(info, "length", 0) or 0, 2),
            "bitrate": round((getattr(info, "bitrate", 0) or 0) / 1000) or None,
            "sample_rate": getattr(info, "sample_rate", None),
            "channels": getattr(info, "channels", None),
            "bits": getattr(info, "bits_per_sample", None),
        }
    out["pictures"] = len(getattr(f, "pictures", []) or [])
    tags = f.tags
    rows: list[tuple[str, str]] = []
    if isinstance(tags, ID3):
        for frame in tags.values():
            fid = frame.FrameID
            if fid == "APIC":
                out["pictures"] += 1
            elif fid == "USLT":
                out["lyrics"] = str(frame.text)
            elif fid == "TXXX":
                rows.append((frame.desc, " / ".join(str(t) for t in frame.text)))
            else:
                rows.append((_ID3_NAMES.get(fid, fid), str(frame) if hasattr(frame, "text") else frame.pprint()))
    elif isinstance(tags, MP4Tags):
        for k, vals in tags.items():
            if k == "covr":
                out["pictures"] += len(vals)
            elif k == "\xa9lyr":
                out["lyrics"] = "\n".join(_val(v) for v in vals)
            else:
                name = k.split(":")[-1] if k.startswith("----:") else _MP4_NAMES.get(k, k)
                rows.append((name, " / ".join(_val(v) for v in vals)))
    elif tags is not None:
        try:
            items = list(tags.items()) if not isinstance(tags, list) else list(tags)
        except Exception:  # noqa: BLE001
            items = []
        for k, v in items:
            ku = str(k).upper()
            values = v if isinstance(v, list) else [v]
            if ku in ("METADATA_BLOCK_PICTURE", "COVERART"):
                out["pictures"] += len(values)
            elif ku in ("LYRICS", "UNSYNCEDLYRICS"):
                out["lyrics"] = "\n".join(_val(x) for x in values)
            else:
                rows.append((ku, " / ".join(_val(x) for x in values)))
    merged: dict[str, list[str]] = {}
    for k, v in rows:
        merged.setdefault(k, []).append(v)
    out["tags"] = [{"key": k, "value": _clip(" / ".join(vs))} for k, vs in merged.items()]
    return out


def embedded_cover(path: Path) -> tuple[bytes, str] | None:
    from mutagen import File as MutagenFile
    from mutagen.flac import Picture
    from mutagen.id3 import ID3
    from mutagen.mp4 import MP4Cover, MP4Tags

    try:
        f = MutagenFile(str(path))
    except Exception:  # noqa: BLE001
        return None
    if f is None:
        return None
    pics = getattr(f, "pictures", None)
    if pics:
        return pics[0].data, pics[0].mime or "image/jpeg"
    tags = f.tags
    if isinstance(tags, ID3):
        apic = tags.getall("APIC")
        if apic:
            return apic[0].data, apic[0].mime or "image/jpeg"
    elif isinstance(tags, MP4Tags):
        covr = tags.get("covr")
        if covr:
            c = covr[0]
            return bytes(c), "image/png" if c.imageformat == MP4Cover.FORMAT_PNG else "image/jpeg"
    elif tags is not None:
        try:
            blocks = tags.get("METADATA_BLOCK_PICTURE") or tags.get("metadata_block_picture")
        except Exception:  # noqa: BLE001
            blocks = None
        if blocks:
            try:
                pic = Picture(base64.b64decode(blocks[0]))
                return pic.data, pic.mime or "image/jpeg"
            except Exception:  # noqa: BLE001
                return None
    return None


def library_record(db: Session, rel: str) -> dict[str, Any] | None:
    lt = db.scalar(select(LibraryTrack).where(LibraryTrack.path == rel))
    if lt is None:
        lt = next((t for t in db.scalars(select(LibraryTrack).where(LibraryTrack.extra_paths != []))
                   if rel in (t.extra_paths or [])), None)
    if lt is None:
        return None
    return {"id": lt.id, "spotify_track_id": lt.spotify_track_id, "spotify_album_id": lt.spotify_album_id,
            "title": lt.title, "artist": lt.artist, "album": lt.album, "album_artist": lt.album_artist,
            "status": lt.status, "format": lt.format, "bitrate": lt.bitrate, "lossy_source": lt.lossy_source,
            "lyrics_status": lt.lyrics_status, "adopted": lt.adopted, "path": lt.path,
            "extra_paths": lt.extra_paths or [], "added_at": lt.added_at.isoformat() + "Z" if lt.added_at else None}


# --------------------------------------------------------------------------- deletion


def count_tree(path: Path) -> tuple[int, int]:
    """(files, bytes) under ``path`` (or for the single file), without following symlinks."""
    if path.is_symlink() or not path.is_dir():
        try:
            return 1, path.lstat().st_size
        except OSError:
            return 0, 0
    files = size = 0
    for dirpath, _dirs, names in os.walk(path):
        for n in names:
            try:
                size += os.lstat(os.path.join(dirpath, n)).st_size
                files += 1
            except OSError:
                pass
    return files, size


def tracks_under(db: Session, rel: str) -> tuple[list[LibraryTrack], list[LibraryTrack]]:
    """(tracks whose primary file is under ``rel``, other tracks with a hardlinked copy under it)."""
    prefix = rel.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "/%"
    primary = list(db.scalars(select(LibraryTrack).where(
        or_(LibraryTrack.path == rel, LibraryTrack.path.like(prefix, escape="\\")))))
    ids = {t.id for t in primary}
    extras = [t for t in db.scalars(select(LibraryTrack).where(LibraryTrack.extra_paths != []))
              if t.id not in ids and any(_under(p, rel) for p in t.extra_paths or [])]
    return primary, extras


def _remove(path: Path) -> list[str]:
    errors: list[str] = []
    if path.is_dir() and not path.is_symlink():
        def onexc(_fn: Any, p: str, exc: BaseException) -> None:
            errors.append(f"{p}: {exc}")
        shutil.rmtree(path, onexc=onexc)
    else:
        try:
            path.unlink()
        except OSError as exc:
            errors.append(f"{path}: {exc}")
    return errors


def prune_playlists(root: Path, target: str) -> int:
    """Drop entries pointing at deleted files from the .m3u8 playlists in the music root."""
    changed = 0
    root_abs = Path(os.path.abspath(root))
    for pl in sorted(root_abs.glob("*.m3u8")):
        if _under(pl.name, target):
            continue
        try:
            entries = m3u8.read_playlist(pl)
        except OSError:
            continue
        keep = []
        for e in entries:
            entry_abs = Path(os.path.normpath(pl.parent / e.path))
            try:
                entry_rel = PurePosixPath(entry_abs.relative_to(root_abs)).as_posix()
            except ValueError:
                keep.append(e)
                continue
            if _under(entry_rel, target) and not os.path.lexists(entry_abs):
                continue
            keep.append(e)
        if len(keep) != len(entries):
            try:
                m3u8.write_playlist(pl, keep)
                changed += 1
            except OSError as exc:
                log.warning("could not update playlist %s: %s", pl.name, exc)
    return changed


@dataclass
class DiskDelete:
    path: str
    files: int
    bytes: int
    errors: list[str]


def check_deletable(root: Path, rel: str) -> tuple[Path, str]:
    path, rel = resolve(root, rel, follow=False)
    if not rel:
        raise FileBrowserError("the music library root cannot be deleted")
    if not os.path.lexists(path):
        raise FileBrowserError("file not found", 404)
    return path, rel


def delete_preview(db: Session, rel: str, files: int, size: int, is_dir: bool) -> dict[str, Any]:
    primary, extras = tracks_under(db, rel)
    return {"path": rel, "is_dir": is_dir, "files": files, "bytes": size,
            "library_tracks": len(primary), "linked_copies": len(extras)}


def delete_from_disk(root: Path, rel: str) -> DiskDelete:
    """Remove a file or folder tree (no database access; safe to run in a thread)."""
    path, rel = check_deletable(root, rel)
    files, size = count_tree(path)
    errors = _remove(path)
    if os.path.lexists(path):
        files_left, bytes_left = count_tree(path)
        files, size = files - files_left, size - bytes_left
    return DiskDelete(rel, files, size, errors)


def forget_deleted(db: Session, root: Path, rel: str) -> tuple[int, int]:
    """Drop library records whose files under ``rel`` are gone. Returns (removed, updated).

    A track whose primary file was deleted but that still has a hardlinked copy in a
    playlist folder is kept and re-pointed at the copy. Only files that are actually
    gone count, so a partially failed delete leaves the database consistent.
    """
    root_abs = Path(os.path.abspath(root))

    def gone(p: str) -> bool:
        try:
            return not os.path.lexists(safe_join(root_abs, p))
        except PathTraversalError:
            return True

    primary, extras = tracks_under(db, rel)
    removed = updated = 0
    for lt in primary + extras:
        remaining = [p for p in lt.extra_paths or [] if not (_under(p, rel) and gone(p))]
        changed = remaining != list(lt.extra_paths or [])
        lt.extra_paths = remaining
        if _under(lt.path, rel) and gone(lt.path):
            alive = [p for p in remaining if not gone(p)]
            if not alive:
                for it in db.scalars(select(Item).where(Item.library_track_id == lt.id)):
                    it.library_track_id = None
                db.delete(lt)
                removed += 1
                continue
            lt.path, lt.extra_paths = alive[0], alive[1:]
            changed = True
        updated += changed
    db.flush()
    return removed, updated
