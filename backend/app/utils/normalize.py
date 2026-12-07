"""Text normalization, fuzzy matching, and Soulseek filename parsing."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher

AUDIO_EXTENSIONS: frozenset[str] = frozenset(
    {"flac", "mp3", "m4a", "aac", "alac", "ogg", "opus", "wav", "aiff", "aif", "wv", "ape", "mka"}
)
LOSSLESS_EXTENSIONS: frozenset[str] = frozenset({"flac", "wav", "alac", "aiff", "aif", "wv", "ape"})

_FEAT_RE = re.compile(
    r"\s*[\(\[]\s*(?:feat\.?|ft\.?|featuring|with)\s+[^\)\]]*[\)\]]|\s+(?:feat\.?|ft\.?|featuring)\s+.*$",
    re.IGNORECASE,
)
_VERSION_SUFFIX_RE = re.compile(
    r"\s+-\s+(?:\d{4}\s+)?(?:remaster(?:ed)?|mono|stereo|single|radio edit|album version|bonus track|explicit|clean)"
    r"(?:\s+(?:version|edit|mix))?(?:\s+\d{4})?\s*$",
    re.IGNORECASE,
)
_BRACKET_NOISE_RE = re.compile(
    r"\s*[\(\[][^\)\]]*(?:remaster|explicit|clean|deluxe|edition|bonus|mono|stereo|version)[^\)\]]*[\)\]]",
    re.IGNORECASE,
)
_NON_ALNUM_RE = re.compile(r"[^0-9a-z]+")
_WS_RE = re.compile(r"\s+")
_LEADING_NUM_RE = re.compile(
    r"^\s*(?:(?:cd|disc|disk)\s*(?P<disc0>\d{1,2})\s*[-_. ]+)?"
    r"(?:(?P<disc>\d)[-_.](?=\d{2}\b))?"
    r"(?P<track>\d{1,3})(?=\D|$)\s*(?:[-_.)\]]+\s*|\s+)",
    re.IGNORECASE,
)


def strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def normalize(text: str | None) -> str:
    """Lowercase, accent-free, punctuation-free, single-spaced."""
    if not text:
        return ""
    t = strip_accents(text).lower()
    t = t.replace("&", " and ").replace("+", " and ").replace("'", "").replace("’", "")
    t = _NON_ALNUM_RE.sub(" ", t)
    return _WS_RE.sub(" ", t).strip()


def strip_feat(title: str) -> str:
    return _FEAT_RE.sub("", title).strip()


def core_title(title: str) -> str:
    """Title without featuring credits and remaster/edition noise, for searching and matching."""
    t = strip_feat(title)
    t = _VERSION_SUFFIX_RE.sub("", t)
    t = _BRACKET_NOISE_RE.sub("", t)
    return t.strip() or title.strip()


def _token_set_ratio(a: str, b: str) -> float:
    ta, tb = set(a.split()), set(b.split())
    if not ta or not tb:
        return 0.0
    inter = " ".join(sorted(ta & tb))
    diff_a = " ".join(sorted(ta - tb))
    diff_b = " ".join(sorted(tb - ta))
    s1 = f"{inter} {diff_a}".strip()
    s2 = f"{inter} {diff_b}".strip()
    if not inter:
        return SequenceMatcher(None, s1, s2).ratio()
    return max(
        SequenceMatcher(None, inter, s1).ratio(),
        SequenceMatcher(None, inter, s2).ratio(),
        SequenceMatcher(None, s1, s2).ratio(),
    )


def similarity(a: str, b: str) -> float:
    """Fuzzy similarity in [0, 1] of two already-normalized strings."""
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    plain = SequenceMatcher(None, a, b).ratio()
    tokens = _token_set_ratio(a, b)
    # token-set ratio is generous when one side is a subset; temper it by length ratio
    len_ratio = min(len(a), len(b)) / max(len(a), len(b))
    return max(plain, tokens * (0.75 + 0.25 * len_ratio))


def contains_phrase(haystack_norm: str, needle_norm: str) -> bool:
    """Whole-word phrase containment on normalized strings."""
    if not needle_norm:
        return False
    return f" {needle_norm} " in f" {haystack_norm} "


@dataclass(frozen=True)
class ParsedFile:
    full: str
    directory: str
    directory_parts: tuple[str, ...]
    basename: str
    stem: str
    ext: str
    track_number: int | None
    disc_number: int | None
    title_guess: str


def split_remote_path(path: str) -> list[str]:
    """Soulseek paths usually use backslashes; accept both."""
    return [p for p in re.split(r"[\\/]+", path) if p]


def parse_filename(path: str) -> ParsedFile:
    parts = split_remote_path(path)
    basename = parts[-1] if parts else path
    dir_parts = tuple(parts[:-1])
    if "." in basename:
        stem, ext = basename.rsplit(".", 1)
        ext = ext.lower()
    else:
        stem, ext = basename, ""
    track: int | None = None
    disc: int | None = None
    title = stem
    m = _LEADING_NUM_RE.match(stem)
    if m:
        num = int(m.group("track"))
        disc_raw = m.group("disc") or m.group("disc0")
        # "101 Title" style -> disc 1 track 01 only when 3 digits and plausible
        if disc_raw is None and len(m.group("track")) == 3 and 100 < num < 1000 and num % 100 != 0:
            disc, track = num // 100, num % 100
        elif num < 200:
            track = num
            disc = int(disc_raw) if disc_raw else None
        if track is not None:
            title = stem[m.end():]
    # "Artist - Title" -> keep the part after the last " - " as title guess
    if " - " in title:
        title = title.split(" - ")[-1]
    title = title.strip(" -_.")
    return ParsedFile(
        full=path,
        directory="\\".join(dir_parts),
        directory_parts=dir_parts,
        basename=basename,
        stem=stem,
        ext=ext,
        track_number=track,
        disc_number=disc,
        title_guess=title or stem,
    )


def build_search_query(*parts: str) -> str:
    """Soulseek search text: words only, no punctuation that slskd would treat as operators."""
    words: list[str] = []
    seen: set[str] = set()
    for part in parts:
        for w in normalize(strip_accents(part)).split():
            if w in seen or len(w) < 1:
                continue
            seen.add(w)
            words.append(w)
    return " ".join(words)
