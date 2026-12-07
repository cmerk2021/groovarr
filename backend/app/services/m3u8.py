"""Extended M3U (.m3u8) playlists stored in the music root with relative paths."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from app.utils.paths import safe_join, sanitize_component


@dataclass(frozen=True)
class M3UEntry:
    path: str  # relative, forward slashes
    duration: int = -1  # seconds
    title: str = ""


def parse(text: str) -> list[M3UEntry]:
    entries: list[M3UEntry] = []
    pending_info: tuple[int, str] | None = None
    for raw in text.splitlines():
        line = raw.strip().lstrip("﻿")
        if not line:
            continue
        if line.startswith("#EXTINF:"):
            body = line[len("#EXTINF:"):]
            dur_s, _, title = body.partition(",")
            try:
                dur = int(float(dur_s.split()[0])) if dur_s.strip() else -1
            except ValueError:
                dur = -1
            pending_info = (dur, title.strip())
            continue
        if line.startswith("#"):
            continue
        dur, title = pending_info or (-1, "")
        entries.append(M3UEntry(path=line.replace("\\", "/"), duration=dur, title=title))
        pending_info = None
    return entries


def render(entries: list[M3UEntry]) -> str:
    lines = ["#EXTM3U"]
    for e in entries:
        lines.append(f"#EXTINF:{e.duration},{e.title}")
        lines.append(e.path)
    return "\n".join(lines) + "\n"


def relative_entry_path(playlist_file: Path | str, track_path: Path | str) -> str:
    """Path of ``track_path`` relative to the directory holding the playlist, POSIX separators."""
    rel = os.path.relpath(Path(track_path), Path(playlist_file).parent)
    return PurePosixPath(*Path(rel).parts).as_posix()


def insert_entry(
    entries: list[M3UEntry],
    new: M3UEntry,
    predecessors: set[str] | None = None,
    successors: set[str] | None = None,
) -> tuple[list[M3UEntry], bool]:
    """Insert ``new`` keeping request order where possible.

    ``predecessors``/``successors`` are entry paths of sibling tracks that come
    before/after ``new`` in the source (e.g. Spotify playlist) order. The entry is
    placed after the last present predecessor, else before the first present
    successor, else appended. Duplicate paths are never added twice.
    """
    if any(e.path == new.path for e in entries):
        return entries, False
    out = list(entries)
    predecessors = predecessors or set()
    successors = successors or set()
    last_pred = max((i for i, e in enumerate(out) if e.path in predecessors), default=None)
    if last_pred is not None:
        out.insert(last_pred + 1, new)
        return out, True
    first_succ = min((i for i, e in enumerate(out) if e.path in successors), default=None)
    if first_succ is not None:
        out.insert(first_succ, new)
        return out, True
    out.append(new)
    return out, True


def playlist_file(music_root: Path | str, name: str) -> Path:
    base = name[:-5] if name.lower().endswith(".m3u8") else name
    return safe_join(music_root, sanitize_component(base, "Playlist") + ".m3u8")


def read_playlist(path: Path) -> list[M3UEntry]:
    if not path.exists():
        return []
    return parse(path.read_text(encoding="utf-8", errors="replace"))


def write_playlist(path: Path, entries: list[M3UEntry]) -> None:
    tmp = path.with_name(f".{path.name}.groovarr-tmp")
    tmp.write_text(render(entries), encoding="utf-8")
    os.replace(tmp, path)


def add_track(
    music_root: Path | str,
    name: str,
    track_path: Path,
    duration: int,
    title: str,
    predecessor_paths: list[Path] | None = None,
    successor_paths: list[Path] | None = None,
) -> bool:
    """Create or append to ``/music/<name>.m3u8``. Returns True if an entry was added."""
    pl = playlist_file(music_root, name)
    entries = read_playlist(pl)
    new = M3UEntry(path=relative_entry_path(pl, track_path), duration=duration, title=title)
    preds = {relative_entry_path(pl, p) for p in predecessor_paths or []}
    succs = {relative_entry_path(pl, p) for p in successor_paths or []}
    updated, added = insert_entry(entries, new, preds, succs)
    if added or not pl.exists():
        write_playlist(pl, updated)
    return added


def list_playlists(music_root: Path | str) -> list[dict[str, object]]:
    root = Path(music_root)
    if not root.is_dir():
        return []
    out = []
    for p in sorted(root.glob("*.m3u8")):
        try:
            count = len(read_playlist(p))
        except OSError:
            count = 0
        out.append({"name": p.stem, "file": p.name, "tracks": count})
    return out
