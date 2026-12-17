"""Lyrics lookup across sources: lrclib first, lrc.red as the fallback."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from app.core.logging import get_logger
from app.services.enhanced_lrc import embed_text, strip_word_tags, write_sidecar
from app.services.errors import ServiceError
from app.services.lrclib import LrclibClient, Lyrics, LyricsApi
from app.services.lrcred import LrcRedClient
from app.services.tagging import TaggingError, write_lyrics_tag

log = get_logger("lyrics")


def merge(primary: Lyrics | None, fallback: Lyrics | None) -> Lyrics | None:
    """Combine two results, keeping the best of each field (``primary`` wins ties)."""
    if primary is None or fallback is None:
        return primary or fallback
    synced = primary.synced or fallback.synced
    plain = primary.plain or fallback.plain
    enhanced = primary.enhanced or fallback.enhanced
    if enhanced and not synced:
        synced = strip_word_tags(enhanced)
    instrumental = primary.instrumental and not (synced or plain or enhanced)
    src = primary.source if (primary.enhanced or not fallback.enhanced) else fallback.source
    return Lyrics(synced, plain, instrumental, enhanced, src)


class LyricsService:
    """lrclib is the primary source; lrc.red is consulted when lrclib has nothing or lacks word timings."""

    def __init__(
        self,
        primary: LyricsApi | None = None,
        fallback: LyricsApi | None = None,
        word_sync: Callable[[], bool] = lambda: True,
    ) -> None:
        self.primary: LyricsApi = primary or LrclibClient()
        self.fallback: LyricsApi = fallback or LrcRedClient()
        self._word_sync = word_sync

    async def aclose(self) -> None:
        await self.primary.aclose()
        await self.fallback.aclose()

    def _good_enough(self, ly: Lyrics | None) -> bool:
        if ly is None:
            return False
        if ly.instrumental or ly.enhanced:
            return True
        return bool(ly.synced) and not self._word_sync()

    async def lookup(
        self, artist: str, title: str, album: str, duration_s: int, isrc: str | None = None
    ) -> Lyrics | None:
        first: Lyrics | None = None
        first_error: ServiceError | None = None
        try:
            first = await self.primary.lookup(artist, title, album, duration_s, isrc)
        except ServiceError as exc:
            first_error = exc
        if self._good_enough(first):
            return first
        second: Lyrics | None = None
        try:
            second = await self.fallback.lookup(artist, title, album, duration_s, isrc)
        except ServiceError as exc:
            log.info("lrc.red lookup failed: %s", exc)
        result = merge(first, second)
        if result is None and first_error is not None:
            raise first_error
        return result


def apply_to_file(path: Path, ly: Lyrics, mode: str, word_sync: bool) -> Path | None:
    """Embed and/or write the sidecar for an existing audio file (blocking; run in a thread).

    The sidecar is written first and does not depend on the tag write: a file mutagen cannot tag should
    still get its ``.elrc``. If the embed fails the error is only raised when nothing else was written.
    Returns the sidecar path when one was written.
    """
    sidecar = write_sidecar(path, ly, word_sync) if mode in ("sidecar", "both") else None
    text = embed_text(ly, mode, word_sync)
    if text and mode in ("embed", "both"):
        try:
            write_lyrics_tag(path, text)
        except TaggingError as exc:
            if sidecar is None:
                raise
            log.warning("wrote %s but could not embed lyrics in %s: %s", sidecar.name, path.name, exc)
    return sidecar
