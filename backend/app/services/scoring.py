"""Candidate scoring (0-100) for Soulseek files against a Spotify track.

Points (before penalties):
  title similarity        30
  artist mention          12
  album mention            8
  track number match       5
  duration match          15  (7 when slskd gives no length)
  format / bitrate        20
  peer (slot/speed/queue) 10
Penalties: unwanted keywords (live, karaoke, ...) unless the term is in the Spotify
title/album; far-off duration; suspected fake lossless; contradicting track number.
Hard rejects: non-audio, lossy below the minimum bitrate, locked files, and titles
that clearly don't match (similarity below 0.5 with no phrase match).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.utils.normalize import (
    AUDIO_EXTENSIONS,
    LOSSLESS_EXTENSIONS,
    contains_phrase,
    core_title,
    normalize,
    parse_filename,
    similarity,
)

PENALTY_KEYWORDS: tuple[tuple[str, ...], ...] = (
    ("live",),
    ("karaoke",),
    ("instrumental", "instrumentals"),
    ("remix", "remixes", "remixed", "rmx"),
    ("cover", "covers", "covered by"),
    ("demo", "demos"),
    ("acapella", "acappella", "a cappella", "a capella"),
)
KEYWORD_PENALTY = 25.0
MAX_KEYWORD_PENALTY = 50.0

W_TITLE = 30.0
W_ARTIST = 12.0
W_ALBUM = 8.0
W_TRACKNO = 5.0
W_DURATION = 15.0
W_DURATION_UNKNOWN = 7.0
W_QUALITY = 20.0
W_PEER = 10.0
TITLE_REJECT_BELOW = 0.5


@dataclass(frozen=True)
class TrackTarget:
    title: str
    artists: list[str]
    album: str
    album_artist: str
    track_number: int
    disc_number: int
    duration_ms: int


@dataclass(frozen=True)
class SlskFile:
    username: str
    filename: str
    size: int = 0
    extension: str = ""
    bitrate: int | None = None
    sample_rate: int | None = None
    bit_depth: int | None = None
    length: int | None = None  # seconds
    is_vbr: bool = False
    locked: bool = False
    upload_speed: int = 0  # bytes/sec
    free_slot: bool = False
    queue_length: int = 0

    @property
    def ext(self) -> str:
        e = (self.extension or "").lower().lstrip(".")
        return e or parse_filename(self.filename).ext

    @property
    def directory(self) -> str:
        return parse_filename(self.filename).directory

    @property
    def is_lossless(self) -> bool:
        return self.ext in LOSSLESS_EXTENSIONS or (self.ext == "m4a" and (self.bit_depth or 0) > 0)


@dataclass(frozen=True)
class ScoringConfig:
    duration_tolerance: int = 5
    min_lossy_bitrate: int = 256


@dataclass
class ScoreResult:
    score: float
    breakdown: dict[str, float] = field(default_factory=dict)
    rejected: str | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.rejected is None


def effective_bitrate(f: SlskFile) -> int | None:
    """Reported bitrate, or one estimated from size and length."""
    if f.bitrate:
        return f.bitrate
    if f.size and f.length:
        return int(f.size * 8 / f.length / 1000)
    return None


def suspect_fake_lossless(f: SlskFile) -> bool:
    """A 'lossless' file whose size implies a lossy-like bitrate is suspicious."""
    if not f.is_lossless or not f.length or not f.size:
        return False
    est = f.size * 8 / f.length / 1000
    if f.ext == "wav":
        return est < 1000
    return est < 400


def score_quality(f: SlskFile, cfg: ScoringConfig) -> tuple[float, str | None, list[str]]:
    notes: list[str] = []
    ext = f.ext
    if ext not in AUDIO_EXTENSIONS:
        return 0.0, f"not an audio file (.{ext or '?'})", notes
    if f.is_lossless:
        pts = W_QUALITY
        if f.sample_rate and f.sample_rate < 44100:
            pts -= 4
            notes.append("low sample rate")
        return pts, None, notes
    br = effective_bitrate(f)
    min_br = cfg.min_lossy_bitrate
    if br is None:
        notes.append("unknown bitrate")
        return 6.0, None, notes
    # VBR V0 averages ~245 kbps: give VBR files some slack against the minimum
    threshold = min_br - 40 if f.is_vbr else min_br
    if br < threshold:
        return 0.0, f"lossy bitrate {br} kbps below minimum {min_br} kbps", notes
    if br >= 315:
        pts = 14.0
    elif br >= 256:
        pts = 11.0
    elif f.is_vbr and br >= 220:
        pts = 11.0
    else:
        pts = 8.0
    if ext in {"opus", "ogg", "m4a", "aac"}:
        pts += 0.5  # efficient codecs at the same bitrate sound at least as good
    notes.append("lossy source")
    return pts, None, notes


def score_peer(f: SlskFile) -> float:
    pts = 4.0 if f.free_slot else 0.0
    speed_mb = f.upload_speed / 1_000_000
    pts += min(4.0, speed_mb * 4.0)
    if f.queue_length <= 0:
        pts += 2.0
    elif f.queue_length < 10:
        pts += 1.0
    return round(pts, 2)


def score_duration(f: SlskFile, target_ms: int, tolerance: int) -> tuple[float, str | None]:
    if not f.length or not target_ms:
        return W_DURATION_UNKNOWN, None
    diff = abs(f.length - target_ms / 1000.0)
    if diff <= 1.5:
        return W_DURATION, None
    if diff <= tolerance:
        return W_DURATION - 6.0 * (diff / tolerance), None
    if diff <= tolerance * 2:
        return 0.0, f"duration off by {diff:.0f}s"
    return -40.0, f"duration off by {diff:.0f}s"


def keyword_penalty(haystack_norm: str, target: TrackTarget) -> tuple[float, list[str]]:
    protected = " ".join(normalize(x) for x in (target.title, target.album, *target.artists))
    hits: list[str] = []
    for group in PENALTY_KEYWORDS:
        if any(contains_phrase(protected, normalize(kw)) for kw in group):
            continue
        if any(contains_phrase(haystack_norm, normalize(kw)) for kw in group):
            hits.append(group[0])
    return min(MAX_KEYWORD_PENALTY, KEYWORD_PENALTY * len(hits)), hits


def score_file(target: TrackTarget, f: SlskFile, cfg: ScoringConfig | None = None) -> ScoreResult:
    cfg = cfg or ScoringConfig()
    bd: dict[str, float] = {}
    if f.locked:
        return ScoreResult(0.0, bd, "file is locked by the sharer")

    quality, reject, notes = score_quality(f, cfg)
    if reject:
        return ScoreResult(0.0, {"quality": 0.0}, reject, notes)

    parsed = parse_filename(f.filename)
    stem_norm = normalize(parsed.stem)
    title_guess_norm = normalize(parsed.title_guess)
    dirs_norm = [normalize(d) for d in parsed.directory_parts[-3:]]
    hay = " ".join([*dirs_norm, stem_norm])

    # --- title ---
    want_full = normalize(target.title)
    want_core = normalize(core_title(target.title))
    if contains_phrase(stem_norm, want_full) or (want_core and contains_phrase(stem_norm, want_core)):
        title_sim = 1.0
    else:
        title_sim = max(
            similarity(want_core, title_guess_norm),
            similarity(want_full, title_guess_norm),
            similarity(want_core, normalize(core_title(parsed.title_guess))),
        )
    if title_sim < TITLE_REJECT_BELOW:
        # Right artist/album/quality must never carry a file with the wrong title into range.
        return ScoreResult(0.0, {"title": 0.0}, "title does not match", notes)
    title_pts = W_TITLE * title_sim if title_sim >= 0.6 else W_TITLE * title_sim * 0.4
    bd["title"] = round(title_pts, 2)

    # --- artist ---
    artists_norm = [normalize(a) for a in target.artists if a]
    album_artist_norm = normalize(target.album_artist)
    primary = artists_norm[0] if artists_norm else album_artist_norm
    if primary and contains_phrase(hay, primary):
        artist_pts = W_ARTIST
    elif album_artist_norm and contains_phrase(hay, album_artist_norm):
        artist_pts = W_ARTIST
    elif any(contains_phrase(hay, a) for a in artists_norm[1:]):
        artist_pts = W_ARTIST * 0.6
    elif primary and any(similarity(primary, d) >= 0.85 for d in dirs_norm):
        artist_pts = W_ARTIST * 0.5
    else:
        artist_pts = 0.0
    bd["artist"] = round(artist_pts, 2)

    # --- album ---
    album_norm = normalize(core_title(target.album))
    if album_norm and contains_phrase(hay, album_norm):
        album_pts = W_ALBUM
    elif album_norm and any(similarity(album_norm, d) >= 0.8 for d in dirs_norm):
        album_pts = W_ALBUM * 0.6
    else:
        album_pts = 0.0
    bd["album"] = round(album_pts, 2)

    # --- track number ---
    if parsed.track_number is not None:
        if parsed.track_number == target.track_number and (
            parsed.disc_number is None or parsed.disc_number == target.disc_number
        ):
            track_pts = W_TRACKNO
        else:
            track_pts = -3.0
    else:
        track_pts = 0.0
    bd["track_number"] = track_pts

    # --- duration ---
    dur_pts, dur_note = score_duration(f, target.duration_ms, cfg.duration_tolerance)
    bd["duration"] = round(dur_pts, 2)
    if dur_note:
        notes.append(dur_note)

    bd["quality"] = round(quality, 2)
    bd["peer"] = score_peer(f)

    # --- penalties ---
    kw_pen, hits = keyword_penalty(hay, target)
    if kw_pen:
        bd["keywords"] = -kw_pen
        notes.append("keywords: " + ", ".join(hits))
    if suspect_fake_lossless(f):
        bd["fake_lossless"] = -15.0
        notes.append("suspected fake lossless (bitrate too low)")

    total = sum(bd.values())
    return ScoreResult(round(max(0.0, min(100.0, total)), 1), bd, None, notes)
