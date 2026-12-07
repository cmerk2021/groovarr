"""Library path building, filename sanitization, and path-traversal protection."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

_ILLEGAL_RE = re.compile(r'[<>|*\x00-\x1f\x7f]')
_WS_RE = re.compile(r"\s+")
_RESERVED_NAMES = {
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}
MAX_COMPONENT_BYTES = 180

KNOWN_TOKENS = frozenset(
    {"albumartist", "artist", "artists", "album", "title", "track", "tracknumber", "disc", "discfolder",
     "year", "playlist", "totaltracks"}
)
_TOKEN_RE = re.compile(r"\{([a-z]+)\}")


class PathTraversalError(ValueError):
    pass


def sanitize_component(value: str, fallback: str = "_") -> str:
    """Make one path component safe on Linux, Windows/SMB shares, and macOS."""
    s = value.replace("/", "-").replace("\\", "-")
    s = s.replace(": ", " - ").replace(":", "-")
    s = s.replace('"', "'").replace("?", "")
    s = _ILLEGAL_RE.sub("_", s)
    s = _WS_RE.sub(" ", s).strip()
    s = s.lstrip(".").rstrip(". ")
    if s in {"", ".", ".."}:
        s = fallback
    if s.split(".")[0].lower() in _RESERVED_NAMES:
        s = f"{s}_"
    encoded = s.encode("utf-8")
    if len(encoded) > MAX_COMPONENT_BYTES:
        s = encoded[:MAX_COMPONENT_BYTES].decode("utf-8", errors="ignore").rstrip(". ")
    return s or fallback


@dataclass(frozen=True)
class TrackMeta:
    title: str
    artists: list[str]
    album: str
    album_artist: str
    track_number: int
    disc_number: int = 1
    total_discs: int = 1
    total_tracks: int = 1
    release_date: str | None = None

    @property
    def year(self) -> str:
        return (self.release_date or "")[:4]


def validate_pattern(pattern: str) -> None:
    if not pattern.strip():
        raise ValueError("pattern must not be empty")
    if pattern.startswith("/") or ".." in pattern.split("/"):
        raise ValueError("pattern must be relative and must not contain '..'")
    unknown = set(_TOKEN_RE.findall(pattern)) - KNOWN_TOKENS
    if unknown:
        raise ValueError(f"unknown tokens: {', '.join(sorted(unknown))}")
    if "{title}" not in pattern:
        raise ValueError("pattern must contain {title}")


def _tokens(meta: TrackMeta, playlist: str | None) -> dict[str, str]:
    primary = meta.artists[0] if meta.artists else meta.album_artist
    return {
        "albumartist": meta.album_artist or primary or "Unknown Artist",
        "artist": primary or "Unknown Artist",
        "artists": ", ".join(meta.artists) or meta.album_artist,
        "album": meta.album or "Unknown Album",
        "title": meta.title or "Unknown Title",
        "track": f"{meta.track_number:02d}",
        "tracknumber": str(meta.track_number),
        "totaltracks": str(meta.total_tracks),
        "disc": str(meta.disc_number),
        "discfolder": f"Disc {meta.disc_number}" if meta.total_discs > 1 else "",
        "year": meta.year,
        "playlist": playlist or "",
    }


def build_relative_path(pattern: str, meta: TrackMeta, ext: str, playlist: str | None = None) -> str:
    """Render ``pattern`` into a relative POSIX path (with extension), sanitizing each segment.

    Each ``/``-separated segment of the pattern becomes exactly one directory level;
    token values can never introduce extra levels. Segments that render empty
    (e.g. ``{discfolder}`` on single-disc albums) are dropped.
    """
    tokens = _tokens(meta, playlist)
    segments: list[str] = []
    raw_segments = [s for s in pattern.split("/")]
    for idx, seg in enumerate(raw_segments):
        rendered = _TOKEN_RE.sub(lambda m: tokens.get(m.group(1), ""), seg)
        # tidy separators left dangling by empty tokens, e.g. "{year} - {album}" with no year
        rendered = re.sub(r"^\s*[-_.]\s+|\s+[-_.]\s*$", "", rendered).strip()
        if not rendered:
            continue
        is_last = idx == len(raw_segments) - 1
        segments.append(sanitize_component(rendered, fallback="Unknown" if not is_last else "Track"))
    if not segments:
        segments = [sanitize_component(meta.title, "Track")]
    ext = ext.lower().lstrip(".")
    return str(PurePosixPath(*segments)) + (f".{ext}" if ext else "")


def safe_join(root: Path | str, relative: str) -> Path:
    """Join ``relative`` under ``root``; raise if the result escapes ``root``."""
    root_p = Path(os.path.abspath(root))
    rel = relative.replace("\\", "/")
    if rel.startswith("/") or re.match(r"^[A-Za-z]:", rel):
        raise PathTraversalError(f"absolute path not allowed: {relative!r}")
    candidate = Path(os.path.normpath(root_p / rel))
    if candidate != root_p and root_p not in candidate.parents:
        raise PathTraversalError(f"path escapes root: {relative!r}")
    return candidate


def ensure_within(root: Path | str, path: Path | str) -> Path:
    """Verify an absolute path (symlinks resolved) is inside ``root``."""
    root_p = Path(os.path.realpath(root))
    p = Path(os.path.realpath(path))
    if p != root_p and root_p not in p.parents:
        raise PathTraversalError(f"{path} is outside {root}")
    return p


def map_remote_path(path: str, remote_root: str, local_root: Path | str) -> Path:
    """Translate a path slskd reports (its own filesystem) to our container path.

    Only applied when ``remote_root`` is configured and differs from ``local_root``.
    """
    p = path.replace("\\", "/")
    rr = remote_root.replace("\\", "/").rstrip("/")
    if rr and (p == rr or p.startswith(rr + "/")):
        rel = p[len(rr):].lstrip("/")
        return safe_join(local_root, rel)
    return Path(p)


def relative_to_root(root: Path | str, path: Path | str) -> str:
    return PurePosixPath(Path(path).relative_to(Path(root))).as_posix()
