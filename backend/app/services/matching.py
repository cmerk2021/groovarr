"""Turning slskd search responses into ranked candidates, per track and per album folder."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from app.services.scoring import ScoreResult, ScoringConfig, SlskFile, TrackTarget, score_file
from app.utils.normalize import AUDIO_EXTENSIONS, parse_filename

MAX_CANDIDATES_PER_ITEM = 10
MIN_FOLDER_COVERAGE = 0.5


@dataclass
class ScoredFile:
    file: SlskFile
    result: ScoreResult

    @property
    def score(self) -> float:
        return self.result.score


@dataclass
class FolderMatch:
    username: str
    directory: str
    score: float
    coverage: float
    mean_score: float
    assignments: dict[int, ScoredFile] = field(default_factory=dict)  # target index -> file


def files_from_responses(responses: list[dict[str, Any]], blacklist: set[tuple[str, str]]) -> list[SlskFile]:
    """Flatten slskd search responses into SlskFile objects, dropping blacklisted/locked/non-audio."""
    out: list[SlskFile] = []
    for resp in responses:
        username = resp.get("username") or ""
        speed = int(resp.get("uploadSpeed") or 0)
        free = bool(resp.get("hasFreeUploadSlot"))
        queue = int(resp.get("queueLength") or 0)
        for f in resp.get("files") or []:
            filename = f.get("filename") or ""
            if (username, filename) in blacklist:
                continue
            ext = (f.get("extension") or parse_filename(filename).ext or "").lower().lstrip(".")
            if ext not in AUDIO_EXTENSIONS:
                continue
            out.append(
                SlskFile(
                    username=username,
                    filename=filename,
                    size=int(f.get("size") or 0),
                    extension=ext,
                    bitrate=f.get("bitRate") or None,
                    sample_rate=f.get("sampleRate") or None,
                    bit_depth=f.get("bitDepth") or None,
                    length=f.get("length") or None,
                    is_vbr=bool(f.get("isVariableBitRate")),
                    locked=bool(f.get("isLocked")),
                    upload_speed=speed,
                    free_slot=free,
                    queue_length=queue,
                )
            )
    return out


def rank_for_track(
    target: TrackTarget, files: list[SlskFile], cfg: ScoringConfig, limit: int = MAX_CANDIDATES_PER_ITEM
) -> list[ScoredFile]:
    scored = [ScoredFile(f, score_file(target, f, cfg)) for f in files]
    ok = [s for s in scored if s.result.ok]
    # tie-break: lossless first, then free slot, then speed
    ok.sort(
        key=lambda s: (s.score, s.file.is_lossless, s.file.free_slot, s.file.upload_speed),
        reverse=True,
    )
    # one entry per (user, filename)
    seen: set[tuple[str, str]] = set()
    unique: list[ScoredFile] = []
    for s in ok:
        key = (s.file.username, s.file.filename)
        if key in seen:
            continue
        seen.add(key)
        unique.append(s)
        if len(unique) >= limit:
            break
    return unique


def group_by_folder(files: list[SlskFile]) -> dict[tuple[str, str], list[SlskFile]]:
    groups: dict[tuple[str, str], list[SlskFile]] = defaultdict(list)
    for f in files:
        groups[(f.username, f.directory)].append(f)
    return groups


def score_folder(
    targets: list[TrackTarget], files: list[SlskFile], cfg: ScoringConfig, floor: float
) -> FolderMatch | None:
    """Assign each target its best distinct file in one folder (greedy by score)."""
    if not files or not targets:
        return None
    pairs: list[tuple[float, int, int, ScoreResult]] = []
    for ti, t in enumerate(targets):
        for fi, f in enumerate(files):
            r = score_file(t, f, cfg)
            if r.ok and r.score >= floor:
                pairs.append((r.score, ti, fi, r))
    pairs.sort(key=lambda p: p[0], reverse=True)
    used_t: set[int] = set()
    used_f: set[int] = set()
    assignments: dict[int, ScoredFile] = {}
    for _score, ti, fi, r in pairs:
        if ti in used_t or fi in used_f:
            continue
        used_t.add(ti)
        used_f.add(fi)
        assignments[ti] = ScoredFile(files[fi], r)
    if not assignments:
        return None
    coverage = len(assignments) / len(targets)
    mean = sum(a.score for a in assignments.values()) / len(assignments)
    lossless_share = sum(1 for a in assignments.values() if a.file.is_lossless) / len(assignments)
    folder_score = 0.55 * coverage * 100 + 0.40 * mean + 5.0 * lossless_share
    first = files[0]
    return FolderMatch(
        username=first.username,
        directory=first.directory,
        score=round(folder_score, 1),
        coverage=round(coverage, 3),
        mean_score=round(mean, 1),
        assignments=assignments,
    )


def best_folder(
    targets: list[TrackTarget], files: list[SlskFile], cfg: ScoringConfig, floor: float
) -> FolderMatch | None:
    """Best single-user folder covering the targets, or None if none is good enough."""
    best: FolderMatch | None = None
    for _key, group in group_by_folder(files).items():
        m = score_folder(targets, group, cfg, floor)
        if m is None or m.coverage < MIN_FOLDER_COVERAGE or len(m.assignments) < min(2, len(targets)):
            continue
        if best is None or m.score > best.score:
            best = m
    return best
