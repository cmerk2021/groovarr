"""Enhanced LRC (word-synced) helpers and lyric sidecar files.

Enhanced LRC adds a ``<mm:ss.xx>`` stamp before every word, after the usual ``[mm:ss.xx]`` line stamp::

    [00:03.73]<00:03.73>Is <00:04.14>this <00:04.53>just <00:04.89>fantasy? <00:06.37>

Navidrome reads these from ``<track>.elrc`` (ahead of ``.lrc`` in its default ``LyricsPriority``).
Plain ``.lrc`` files are still written when no word timings exist.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

import yaml

from app.core.logging import get_logger

log = get_logger("lyrics")

SIDECAR_LRC = ".lrc"
SIDECAR_ELRC = ".elrc"

_WORD_TAG = re.compile(r"<\d{1,3}:\d{2}(?:[.:]\d{1,3})?>")
_LINE_TAG = re.compile(r"^\s*\[\d{1,3}:\d{2}(?:[.:]\d{1,3})?\]")


def is_enhanced(text: str | None) -> bool:
    """True when ``text`` is LRC with inline word stamps."""
    if not text:
        return False
    return any(_LINE_TAG.match(line) and _WORD_TAG.search(line) for line in text.splitlines())


def strip_word_tags(text: str) -> str:
    """Enhanced LRC -> plain line-synced LRC (what every LRC player understands)."""
    out = []
    for line in text.splitlines():
        out.append(re.sub(r"[ \t]{2,}", " ", _WORD_TAG.sub("", line)).rstrip())
    return "\n".join(out)


def _stamp(ms: int, brackets: str) -> str:
    cs = max(0, int(round(ms / 10)))
    minutes, rem = divmod(cs, 6000)
    seconds, hundredths = divmod(rem, 100)
    return f"{brackets[0]}{minutes:02d}:{seconds:02d}.{hundredths:02d}{brackets[1]}"


def _int(v: Any) -> int | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return int(v)
    return None


def _clean_text(v: Any) -> str:
    return str(v).replace("\r", "").replace("\n", " ") if v is not None else ""


def parse_lyricsfile(raw: str | None) -> dict[str, Any] | None:
    if not raw or not raw.strip():
        return None
    try:
        doc = yaml.safe_load(raw)
    except yaml.YAMLError:
        return None
    return doc if isinstance(doc, dict) else None


def lyricsfile_to_lrc(doc: dict[str, Any]) -> tuple[str | None, str | None]:
    """Lyricsfile document -> ``(enhanced_lrc, line_synced_lrc)``; either may be ``None``.

    ``enhanced_lrc`` is only produced when at least one line carries word timings.
    """
    lines = doc.get("lines")
    if not isinstance(lines, list):
        return None, None
    rows: list[tuple[int, str, str | None]] = []  # (start_ms, line text, enhanced body)
    any_words = False
    for ln in lines:
        if not isinstance(ln, dict):
            continue
        start = _int(ln.get("start_ms"))
        text = _clean_text(ln.get("text")).strip()
        words = [w for w in (ln.get("words") or []) if isinstance(w, dict)] if isinstance(ln.get("words"), list) else []
        timed = [(w, _int(w.get("start_ms"))) for w in words if _clean_text(w.get("text")) != ""]
        timed = [(w, s) for w, s in timed if s is not None]
        body: str | None = None
        if timed:
            body = "".join(f"{_stamp(s, '<>')}{_clean_text(w.get('text'))}" for w, s in timed)
            last_end = _int(timed[-1][0].get("end_ms"))
            if last_end is not None:
                body = body.rstrip() + " " + _stamp(last_end, "<>")
            if start is None:
                start = timed[0][1]
            if not text:
                text = "".join(_clean_text(w.get("text")) for w, _ in timed).strip()
            any_words = True
        if start is None:
            continue
        rows.append((start, text, body))
    if not rows:
        return None, None
    rows.sort(key=lambda r: r[0])
    header = _header(doc)
    synced = "\n".join(header + [f"{_stamp(s, '[]')}{t}" for s, t, _ in rows])
    enhanced = None
    if any_words:
        enhanced = "\n".join(
            header + [f"{_stamp(s, '[]')}{b if b is not None else t}" for s, t, b in rows]
        )
    return enhanced, synced


def lyricsfile_plain(doc: dict[str, Any]) -> str | None:
    plain = doc.get("plain")
    if isinstance(plain, str) and plain.strip():
        return plain.strip("\n")
    lines = doc.get("lines")
    if isinstance(lines, list):
        texts = [_clean_text(ln.get("text")) for ln in lines if isinstance(ln, dict)]
        if any(t.strip() for t in texts):
            return "\n".join(texts)
    return None


def _header(doc: dict[str, Any]) -> list[str]:
    meta = doc.get("metadata")
    if not isinstance(meta, dict):
        return []
    out = []
    for tag, key in (("ti", "title"), ("ar", "artist"), ("al", "album")):
        v = meta.get(key)
        if isinstance(v, str) and v.strip():
            out.append(f"[{tag}:{_clean_text(v).strip()}]")
    return out


# ------------------------------------------------------------------------------ sidecar files

def sidecar_for(ly: Any, word_sync: bool) -> tuple[str, str] | None:
    """Pick ``(extension, text)`` for the sidecar: ``.elrc`` for word-synced, else ``.lrc``."""
    if word_sync and getattr(ly, "enhanced", None):
        return SIDECAR_ELRC, ly.enhanced
    text = ly.synced or ly.plain
    return (SIDECAR_LRC, text) if text else None


def embed_text(ly: Any, mode: str, word_sync: bool) -> str | None:
    """Text for the embedded tag.

    Players that show raw LRC would display the ``<..>`` word stamps, so the tag carries plain line-synced
    LRC. Only in embed-only mode (no ``.elrc`` sidecar to carry the word timings) is the enhanced text embedded.
    """
    if ly is None:
        return None
    if mode == "embed" and word_sync and getattr(ly, "enhanced", None):
        return ly.enhanced
    return ly.synced or ly.plain


def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_name(f".{path.name}.groovarr-tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def write_sidecar(audio: Path, ly: Any, word_sync: bool) -> Path | None:
    """Write the lyric sidecar next to ``audio`` and drop the one it supersedes.

    ``.elrc`` and ``.lrc`` are mutually exclusive: Navidrome prefers ``.elrc``, so a stale one would shadow
    newer line-synced lyrics, and a leftover ``.lrc`` is redundant once ``.elrc`` exists (the "move").
    """
    pick = sidecar_for(ly, word_sync)
    if pick is None:
        return None
    ext, text = pick
    dest = audio.with_suffix(ext)
    _atomic_write(dest, text)
    other = audio.with_suffix(SIDECAR_LRC if ext == SIDECAR_ELRC else SIDECAR_ELRC)
    other.unlink(missing_ok=True)
    return dest


def promote_local_lrc(audio: Path) -> bool:
    """Rename an existing ``.lrc`` that already holds word stamps to ``.elrc`` (no network needed)."""
    lrc = audio.with_suffix(SIDECAR_LRC)
    elrc = audio.with_suffix(SIDECAR_ELRC)
    if elrc.exists() or not lrc.is_file():
        return False
    try:
        if not is_enhanced(lrc.read_text(encoding="utf-8", errors="replace")):
            return False
        os.replace(lrc, elrc)
    except OSError as exc:
        log.info("could not rename %s: %s", lrc.name, exc)
        return False
    return True
