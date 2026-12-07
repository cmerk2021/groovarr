"""Tag writing with mutagen. Existing tags are wiped; only Spotify metadata is written."""

from __future__ import annotations

import base64
from dataclasses import dataclass, field
from pathlib import Path

from mutagen import File as MutagenFile
from mutagen.flac import FLAC, Picture
from mutagen.id3 import (
    APIC,
    ID3,
    TALB,
    TCON,
    TDOR,
    TDRC,
    TIT2,
    TPE1,
    TPE2,
    TPOS,
    TRCK,
    TSRC,
    TXXX,
    USLT,
    ID3NoHeaderError,
)
from mutagen.mp4 import MP4, MP4Cover, MP4FreeForm
from mutagen.oggopus import OggOpus
from mutagen.oggvorbis import OggVorbis
from mutagen.wave import WAVE


@dataclass
class TagData:
    title: str
    artists: list[str]
    album: str
    album_artist: str
    track_number: int
    total_tracks: int
    disc_number: int
    total_discs: int
    release_date: str | None = None
    genres: list[str] = field(default_factory=list)
    isrc: str | None = None
    spotify_track_id: str | None = None
    spotify_album_id: str | None = None

    @property
    def year(self) -> str:
        return (self.release_date or "")[:4]


class TaggingError(Exception):
    pass


def _vorbis_map(t: TagData, lyrics: str | None) -> dict[str, list[str]]:
    m: dict[str, list[str]] = {
        "TITLE": [t.title],
        "ARTIST": list(t.artists) or [t.album_artist],
        "ARTISTS": list(t.artists) or [t.album_artist],
        "ALBUM": [t.album],
        "ALBUMARTIST": [t.album_artist],
        "TRACKNUMBER": [str(t.track_number)],
        "TRACKTOTAL": [str(t.total_tracks)],
        "TOTALTRACKS": [str(t.total_tracks)],
        "DISCNUMBER": [str(t.disc_number)],
        "DISCTOTAL": [str(t.total_discs)],
        "TOTALDISCS": [str(t.total_discs)],
    }
    if t.release_date:
        m["DATE"] = [t.release_date]
        m["ORIGINALDATE"] = [t.release_date]
        m["YEAR"] = [t.year]
    if t.genres:
        m["GENRE"] = list(t.genres)
    if t.isrc:
        m["ISRC"] = [t.isrc]
    if t.spotify_track_id:
        m["SPOTIFY_TRACK_ID"] = [t.spotify_track_id]
    if t.spotify_album_id:
        m["SPOTIFY_ALBUM_ID"] = [t.spotify_album_id]
    if lyrics:
        m["LYRICS"] = [lyrics]
    return m


def _picture(cover: bytes) -> Picture:
    pic = Picture()
    pic.type = 3
    pic.mime = "image/png" if cover[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"
    pic.desc = "Cover"
    pic.data = cover
    return pic


def _id3_frames(tags: ID3, t: TagData, cover: bytes | None, lyrics: str | None) -> None:
    tags.add(TIT2(encoding=3, text=t.title))
    tags.add(TPE1(encoding=3, text=list(t.artists) or [t.album_artist]))
    tags.add(TALB(encoding=3, text=t.album))
    tags.add(TPE2(encoding=3, text=t.album_artist))
    tags.add(TRCK(encoding=3, text=f"{t.track_number}/{t.total_tracks}"))
    tags.add(TPOS(encoding=3, text=f"{t.disc_number}/{t.total_discs}"))
    if t.release_date:
        tags.add(TDRC(encoding=3, text=t.release_date))
        tags.add(TDOR(encoding=3, text=t.release_date))
    if t.genres:
        tags.add(TCON(encoding=3, text=list(t.genres)))
    if t.isrc:
        tags.add(TSRC(encoding=3, text=t.isrc))
    if len(t.artists) > 1:
        tags.add(TXXX(encoding=3, desc="ARTISTS", text=list(t.artists)))
    if t.spotify_track_id:
        tags.add(TXXX(encoding=3, desc="SPOTIFY_TRACK_ID", text=t.spotify_track_id))
    if t.spotify_album_id:
        tags.add(TXXX(encoding=3, desc="SPOTIFY_ALBUM_ID", text=t.spotify_album_id))
    if cover:
        mime = "image/png" if cover[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"
        tags.add(APIC(encoding=3, mime=mime, type=3, desc="Cover", data=cover))
    if lyrics:
        tags.add(USLT(encoding=3, lang="eng", desc="", text=lyrics))


def write_tags(path: Path, t: TagData, cover: bytes | None = None, lyrics: str | None = None) -> None:
    """Wipe all tags on ``path`` and write ``t``. Synchronous; call via a thread."""
    ext = path.suffix.lower().lstrip(".")
    try:
        if ext == "mp3":
            try:
                ID3(str(path)).delete()
            except ID3NoHeaderError:
                pass
            try:
                from mutagen.apev2 import APEv2

                APEv2(str(path)).delete()
            except Exception:  # noqa: BLE001 - no APE tag present
                pass
            tags = ID3()
            _id3_frames(tags, t, cover, lyrics)
            tags.save(str(path), v2_version=4)
        elif ext == "flac":
            f = FLAC(str(path))
            f.delete()
            f.clear_pictures()
            for k, v in _vorbis_map(t, lyrics).items():
                f[k] = v
            if cover:
                f.add_picture(_picture(cover))
            f.save()
        elif ext in ("ogg", "opus"):
            f = OggOpus(str(path)) if ext == "opus" else OggVorbis(str(path))
            f.delete()
            f = OggOpus(str(path)) if ext == "opus" else OggVorbis(str(path))
            for k, v in _vorbis_map(t, lyrics).items():
                f[k] = v
            if cover:
                f["METADATA_BLOCK_PICTURE"] = [base64.b64encode(_picture(cover).write()).decode("ascii")]
            f.save()
        elif ext in ("m4a", "mp4", "aac", "alac"):
            f = MP4(str(path))
            f.delete()
            f = MP4(str(path))
            if f.tags is None:
                f.add_tags()
            tg = f.tags
            assert tg is not None
            tg["\xa9nam"] = [t.title]
            tg["\xa9ART"] = list(t.artists) or [t.album_artist]
            tg["\xa9alb"] = [t.album]
            tg["aART"] = [t.album_artist]
            tg["trkn"] = [(t.track_number, t.total_tracks)]
            tg["disk"] = [(t.disc_number, t.total_discs)]
            if t.release_date:
                tg["\xa9day"] = [t.release_date]
            if t.genres:
                tg["\xa9gen"] = list(t.genres)
            if lyrics:
                tg["\xa9lyr"] = [lyrics]
            ff = "----:com.apple.iTunes:"
            if t.isrc:
                tg[ff + "ISRC"] = [MP4FreeForm(t.isrc.encode())]
            if len(t.artists) > 1:
                tg[ff + "ARTISTS"] = [MP4FreeForm(a.encode()) for a in t.artists]
            if t.spotify_track_id:
                tg[ff + "SPOTIFY_TRACK_ID"] = [MP4FreeForm(t.spotify_track_id.encode())]
            if t.spotify_album_id:
                tg[ff + "SPOTIFY_ALBUM_ID"] = [MP4FreeForm(t.spotify_album_id.encode())]
            if cover:
                fmt = MP4Cover.FORMAT_PNG if cover[:4] == b"\x89PNG" else MP4Cover.FORMAT_JPEG
                tg["covr"] = [MP4Cover(cover, imageformat=fmt)]
            f.save()
        elif ext == "wav":
            f = WAVE(str(path))
            if f.tags is not None:
                f.delete()
                f = WAVE(str(path))
            f.add_tags()
            assert f.tags is not None
            _id3_frames(f.tags, t, cover, lyrics)  # type: ignore[arg-type]
            f.save()
        else:
            f = MutagenFile(str(path), easy=True)
            if f is None:
                raise TaggingError(f"unsupported format for tagging: .{ext}")
            f.delete()
            f = MutagenFile(str(path), easy=True)
            if f.tags is None:
                f.add_tags()
            f["title"] = t.title
            f["artist"] = list(t.artists)
            f["album"] = t.album
            f["albumartist"] = t.album_artist
            f["tracknumber"] = f"{t.track_number}/{t.total_tracks}"
            f.save()
    except TaggingError:
        raise
    except Exception as exc:  # mutagen raises a variety of errors
        raise TaggingError(f"tagging failed: {exc}") from exc


def write_lyrics_tag(path: Path, lyrics: str) -> None:
    """Add/replace only the lyrics tag (used by the lyrics re-check task)."""
    ext = path.suffix.lower().lstrip(".")
    try:
        if ext == "mp3":
            tags = ID3(str(path))
            tags.delall("USLT")
            tags.add(USLT(encoding=3, lang="eng", desc="", text=lyrics))
            tags.save(str(path), v2_version=4)
        elif ext == "flac":
            f = FLAC(str(path))
            f["LYRICS"] = [lyrics]
            f.save()
        elif ext in ("ogg", "opus"):
            f = OggOpus(str(path)) if ext == "opus" else OggVorbis(str(path))
            f["LYRICS"] = [lyrics]
            f.save()
        elif ext in ("m4a", "mp4"):
            f = MP4(str(path))
            if f.tags is None:
                f.add_tags()
            f.tags["\xa9lyr"] = [lyrics]  # type: ignore[index]
            f.save()
        elif ext == "wav":
            f = WAVE(str(path))
            if f.tags is None:
                f.add_tags()
            f.tags.delall("USLT")  # type: ignore[union-attr]
            f.tags.add(USLT(encoding=3, lang="eng", desc="", text=lyrics))  # type: ignore[union-attr]
            f.save()
    except Exception as exc:  # noqa: BLE001
        raise TaggingError(f"writing lyrics failed: {exc}") from exc


def read_spotify_id(path: Path) -> str | None:
    """Read the SPOTIFY_TRACK_ID custom tag if present (used when adopting files)."""
    try:
        f = MutagenFile(str(path))
    except Exception:  # noqa: BLE001
        return None
    if f is None or f.tags is None:
        return None
    tags = f.tags
    for key in ("SPOTIFY_TRACK_ID", "spotify_track_id", "TXXX:SPOTIFY_TRACK_ID",
                "----:com.apple.iTunes:SPOTIFY_TRACK_ID"):
        try:
            val = tags.get(key)  # type: ignore[union-attr]
        except Exception:  # noqa: BLE001
            val = None
        if val:
            v = val[0] if isinstance(val, list) else getattr(val, "text", [val])[0]
            return bytes(v).decode() if isinstance(v, (bytes, MP4FreeForm)) else str(v)
    return None
