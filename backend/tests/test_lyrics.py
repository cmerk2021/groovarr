"""Word-synced lyrics: Enhanced LRC conversion, sources, sidecar files and the library upgrade scan."""

from __future__ import annotations

import asyncio
import wave

import httpx
import pytest

from app.services import enhanced_lrc as elrc
from app.services.lrclib import LrclibClient, Lyrics
from app.services.lrcred import LrcRedClient
from app.services.lyrics import LyricsService, merge

LYRICSFILE = """
version: '1.0'
metadata:
  title: "Song"
  artist: "Band"
lines:
  - text: "Hello world"
    start_ms: 1000
    end_ms: 3000
    words:
      - {text: "Hello ", start_ms: 1000, end_ms: 1500}
      - {text: "world", start_ms: 1500, end_ms: 3000}
  - text: "Line two"
    start_ms: 4000
    end_ms: 5000
plain: |
  Hello world
  Line two
"""


# ------------------------------------------------------------------ conversion

def test_lyricsfile_to_enhanced_and_line_synced():
    enhanced, synced = elrc.lyricsfile_to_lrc(elrc.parse_lyricsfile(LYRICSFILE))
    assert enhanced.splitlines() == [
        "[ti:Song]", "[ar:Band]",
        "[00:01.00]<00:01.00>Hello <00:01.50>world <00:03.00>",
        "[00:04.00]Line two",
    ]
    assert synced.splitlines()[-2:] == ["[00:01.00]Hello world", "[00:04.00]Line two"]
    assert elrc.is_enhanced(enhanced) and not elrc.is_enhanced(synced)
    assert elrc.strip_word_tags(enhanced).splitlines()[2] == "[00:01.00]Hello world"


def test_lyricsfile_without_words_is_not_enhanced():
    doc = {"lines": [{"text": "a", "start_ms": 0}, {"text": "b", "start_ms": 1500}]}
    enhanced, synced = elrc.lyricsfile_to_lrc(doc)
    assert enhanced is None and synced == "[00:00.00]a\n[00:01.50]b"


@pytest.mark.parametrize("raw", [None, "", "::: not yaml [", "- a\n- b", "lines: 5"])
def test_bad_lyricsfile_is_ignored(raw):
    doc = elrc.parse_lyricsfile(raw)
    assert doc is None or elrc.lyricsfile_to_lrc(doc) == (None, None)


def test_sidecar_pick_and_embed():
    ly = Lyrics("[00:01.00]a", "a", enhanced="[00:01.00]<00:01.00>a <00:02.00>")
    assert elrc.sidecar_for(ly, True) == (".elrc", ly.enhanced)
    assert elrc.sidecar_for(ly, False) == (".lrc", "[00:01.00]a")
    assert elrc.embed_text(ly, "both", True) == "[00:01.00]a"  # sidecar carries the word timings
    assert elrc.embed_text(ly, "embed", True) == ly.enhanced
    assert elrc.embed_text(ly, "embed", False) == "[00:01.00]a"


def test_write_sidecar_moves_lrc_to_elrc_and_back(tmp_path):
    audio = tmp_path / "01 Song.mp3"
    audio.write_bytes(b"x")
    audio.with_suffix(".lrc").write_text("[00:01.00]a")
    word = Lyrics("[00:01.00]a", None, enhanced="[00:01.00]<00:01.00>a <00:02.00>")
    assert elrc.write_sidecar(audio, word, True).suffix == ".elrc"
    assert audio.with_suffix(".elrc").read_text() == word.enhanced
    assert not audio.with_suffix(".lrc").exists()
    # line-synced result replaces a stale .elrc, which would otherwise shadow it in Navidrome
    assert elrc.write_sidecar(audio, Lyrics("[00:02.00]b", None), True).suffix == ".lrc"
    assert not audio.with_suffix(".elrc").exists()
    assert elrc.write_sidecar(audio, Lyrics(None, None, True), True) is None


def test_apply_to_file_writes_sidecar_even_if_embedding_fails(tmp_path):
    from app.services.lyrics import apply_to_file
    from app.services.tagging import TaggingError

    audio = tmp_path / "a.mp3"
    audio.write_bytes(b"not audio")  # mutagen cannot tag this
    ly = Lyrics("[00:01.00]a", None, enhanced="[00:01.00]<00:01.00>a <00:02.00>")
    assert apply_to_file(audio, ly, "both", True).suffix == ".elrc"
    with pytest.raises(TaggingError):  # embed-only: nothing else was written, so the failure surfaces
        apply_to_file(audio, ly, "embed", True)


def test_promote_local_lrc(tmp_path):
    audio = tmp_path / "a.flac"
    audio.write_bytes(b"x")
    audio.with_suffix(".lrc").write_text("[00:01.00]plain line")
    assert not elrc.promote_local_lrc(audio)
    audio.with_suffix(".lrc").write_text("[00:01.00]<00:01.00>word <00:02.00>")
    assert elrc.promote_local_lrc(audio)
    assert audio.with_suffix(".elrc").is_file() and not audio.with_suffix(".lrc").exists()


# ------------------------------------------------------------------ sources

def _lrclib(handler) -> LrclibClient:
    c = LrclibClient(min_interval=0)
    c._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return c


def _record(**kw):
    base = {"trackName": "Song", "artistName": "Band", "duration": 100, "instrumental": False,
            "plainLyrics": "Hello world", "syncedLyrics": "[00:01.00] Hello world", "hasWordSync": False}
    return base | kw


async def test_lrclib_converts_word_synced_lyricsfile():
    def handler(req):
        return httpx.Response(200, json=_record(hasWordSync=True, lyricsfile=LYRICSFILE))

    ly = await _lrclib(handler).lookup("Band", "Song", "Album", 100)
    assert ly.status == "enhanced" and "<00:01.50>world" in ly.enhanced
    assert ly.synced == "[00:01.00] Hello world"  # lrclib's own line-synced text is kept


async def test_lrclib_searches_for_word_synced_when_exact_match_is_line_synced():
    calls = []

    def handler(req):
        calls.append(req.url.path)
        if req.url.path == "/api/get":
            return httpx.Response(200, json=_record())
        return httpx.Response(200, json=[_record(id=2, hasWordSync=True, lyricsfile=LYRICSFILE)])

    ly = await _lrclib(handler).lookup("Band", "Song", "Album", 100)
    assert calls == ["/api/get", "/api/search"] and ly.status == "enhanced"
    assert ly.synced == "[00:01.00] Hello world"


async def test_lrclib_search_ignores_wrong_duration():
    def handler(req):
        if req.url.path == "/api/get":
            return httpx.Response(404, json={"name": "TrackNotFound"})
        return httpx.Response(200, json=[_record(duration=300, hasWordSync=True, lyricsfile=LYRICSFILE)])

    assert await _lrclib(handler).lookup("Band", "Song", "Album", 100) is None


def _lrcred(handler) -> LrcRedClient:
    c = LrcRedClient(min_interval=0)
    c._client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="")
    return c


async def test_lrcred_by_isrc():
    seen = []

    def handler(req):
        seen.append(req.url.path)
        return httpx.Response(200, text=LYRICSFILE)

    ly = await _lrcred(handler).lookup("Band", "Song", "Album", 100, "gb-um7-10-29604")
    assert seen == ["/s/GBUM71029604.lyricsfile.yaml"]
    assert ly.status == "enhanced" and ly.source == "lrc.red" and ly.plain == "Hello world\nLine two"


async def test_lrcred_searches_without_isrc_and_requires_a_close_match():
    def handler(req):
        if req.url.path == "/search.json":
            return httpx.Response(200, json={"hits": [
                {"isrc": "GBXXX0000001", "title": "Song (Slowed)", "artist": "Band", "duration": 100, "byModel": True},
                {"isrc": "GBXXX0000002", "title": "Other Thing", "artist": "Someone", "duration": 100},
                {"isrc": "GBXXX0000003", "title": "Song", "artist": "Band", "duration": 101},
            ]})
        assert req.url.path == "/s/GBXXX0000003.lyricsfile.yaml"
        return httpx.Response(200, text=LYRICSFILE)

    assert (await _lrcred(handler).lookup("Band", "Song", "Album", 100)).status == "enhanced"


async def test_lrcred_not_found_is_none():
    assert await _lrcred(lambda r: httpx.Response(404)).lookup("Band", "Song", "A", 100, "GBXXX0000003") is None


class Stub:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls = result, error, 0

    async def lookup(self, *a, **k):
        self.calls += 1
        if self.error:
            raise self.error
        return self.result

    async def aclose(self):
        pass


async def test_service_prefers_lrclib_and_skips_fallback_when_word_synced():
    word = Lyrics("s", "p", enhanced="[00:01.00]<00:01.00>a <00:02.00>")
    primary, fallback = Stub(word), Stub(Lyrics("x", None))
    assert await LyricsService(primary, fallback).lookup("a", "b", "c", 1) is word
    assert fallback.calls == 0


async def test_service_falls_back_for_word_sync_and_merges():
    line = Lyrics("[00:01.00]a", "a")
    word = Lyrics(None, None, enhanced="[00:01.00]<00:01.00>a <00:02.00>", source="lrc.red")
    ly = await LyricsService(Stub(line), Stub(word)).lookup("a", "b", "c", 1)
    assert ly.status == "enhanced" and ly.synced == "[00:01.00]a" and ly.source == "lrc.red"


async def test_service_skips_fallback_when_word_sync_disabled_and_line_synced_found():
    fallback = Stub(Lyrics(None, "p"))
    svc = LyricsService(Stub(Lyrics("[00:01.00]a", None)), fallback, word_sync=lambda: False)
    assert (await svc.lookup("a", "b", "c", 1)).status == "synced" and fallback.calls == 0


async def test_service_uses_fallback_when_lrclib_is_missing_or_down():
    from app.services.errors import ServiceUnavailable

    found = Lyrics(None, "plain")
    assert (await LyricsService(Stub(None), Stub(found)).lookup("a", "b", "c", 1)) is found
    down = Stub(error=ServiceUnavailable("lrclib", "down"))
    assert (await LyricsService(down, Stub(found)).lookup("a", "b", "c", 1)) is found
    with pytest.raises(ServiceUnavailable):
        await LyricsService(down, Stub(None)).lookup("a", "b", "c", 1)


def test_merge_fills_gaps():
    m = merge(Lyrics(None, "plain"), Lyrics("[00:01.00]a", None))
    assert (m.synced, m.plain, m.status) == ("[00:01.00]a", "plain", "synced")


# ------------------------------------------------------------------ upgrade scan

@pytest.fixture
async def client(tmp_env, monkeypatch):
    monkeypatch.setenv("GROOVARR_DISABLE_WORKERS", "true")
    from app.core import config

    config.reset_env()
    from app.main import create_app

    app = create_app()
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test",
                                     headers={"x-groovarr-request": "1"}, timeout=30) as c:
            assert (await c.post("/api/auth/setup-admin",
                                 json={"username": "admin", "password": "password123"})).status_code == 200
            yield c


def _track(music, name: str, title: str, status: str, lrc: str | None = None, isrc: str | None = None) -> int:
    from app.db.models import Item, LibraryTrack, Request
    from app.db.session import session_scope

    audio = music / "Band" / "Album" / f"{name}.mp3"
    audio.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(audio), "wb") as w:  # content is irrelevant: tags are only written in "embed"/"both" modes
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000), w.writeframes(b"\0\0" * 80)
    if lrc is not None:
        audio.with_suffix(".lrc").write_text(lrc)
    with session_scope() as db:
        lt = LibraryTrack(spotify_track_id=f"sp-{name}", path=str(audio.relative_to(music)), title=title,
                          artist="Band", album="Album", duration_ms=100000, lyrics_status=status)
        db.add(lt)
        db.flush()
        if isrc:
            req = Request(kind="track", spotify_id=f"sp-{name}", title=title)
            db.add(req)
            db.flush()
            db.add(Item(request_id=req.id, spotify_track_id=f"sp-{name}", title=title, artists=["Band"],
                        album="Album", album_artist="Band", duration_ms=100000, isrc=isrc,
                        library_track_id=lt.id))
        return lt.id


async def _wait_done(c, timeout=15.0) -> dict:
    for _ in range(int(timeout / 0.1)):
        data = (await c.get("/api/lyrics/upgrade")).json()
        if data["state"] in ("done", "pending", "dismissed", "not_needed"):
            return data
        await asyncio.sleep(0.1)
    raise AssertionError("scan did not finish")


async def test_upgrade_prompt_state_and_scan(client, tmp_env):
    from app.db.models import LibraryTrack, Setting
    from app.db.session import session_scope
    from app.services import lyrics_upgrade

    music = tmp_env / "music"
    await client.put("/api/settings", json={"lyrics_mode": "sidecar"})  # the fake audio files cannot be tagged
    assert (await client.get("/api/lyrics/upgrade")).json()["state"] == "not_needed"  # fresh install: no prompt

    # mock lyrics: titles of length % 4 == 0 are word-synced, % 3 == 0 plain-only, others line-synced
    upgrade = _track(music, "01", "Song", "synced", lrc="[00:01.00] Song")        # -> .elrc
    local = _track(music, "02", "Odd One", "synced", lrc="[00:01.00]<00:01.00>x <00:02.00>")  # renamed locally
    keep = _track(music, "03", "Nothing", "synced", lrc="[00:01.00] Nothing")     # nothing better: untouched
    fresh = _track(music, "04", "Four", "missing", isrc="GBXXX0000009")           # missing -> word-synced
    done = _track(music, "05", "Done", "enhanced")                                # already enhanced: skipped

    # An existing library at first start of 1.1 is offered the upgrade
    with session_scope() as db:
        db.delete(db.get(Setting, lyrics_upgrade.KEY))
    assert lyrics_upgrade.init_state() == "pending"
    data = (await client.get("/api/lyrics/upgrade")).json()
    assert data["state"] == "pending" and data["eligible"] == 4

    r = await client.post("/api/lyrics/upgrade/start")
    assert r.status_code == 200 and r.json()["state"] == "running"
    data = await _wait_done(client)
    assert data["state"] == "done" and data["scanned"] == 4, data
    assert data["upgraded"] == 3 and data["enhanced"] == 4

    band = music / "Band" / "Album"
    assert (band / "01.elrc").read_text().startswith("[00:01.00]<00:01.00>Song")
    assert not (band / "01.lrc").exists()
    assert (band / "02.elrc").is_file() and not (band / "02.lrc").exists()
    assert (band / "03.lrc").read_text() == "[00:01.00] Nothing" and not (band / "03.elrc").exists()
    assert (band / "04.elrc").is_file()
    assert not (band / "05.elrc").exists()
    with session_scope() as db:
        st = {i: db.get(LibraryTrack, i).lyrics_status for i in (upgrade, local, keep, fresh, done)}
    assert st == {upgrade: "enhanced", local: "enhanced", keep: "synced", fresh: "enhanced", done: "enhanced"}


async def test_dismiss_and_interrupted_scan_resumes(client, tmp_env):
    from app.db.session import session_scope
    from app.services import lyrics_upgrade

    music = tmp_env / "music"
    await client.put("/api/settings", json={"lyrics_mode": "sidecar"})
    ids = [_track(music, f"{n:02d}", "Song", "synced", lrc="[00:01.00] Song") for n in range(3)]
    with session_scope() as db:
        lyrics_upgrade._save(db, {**lyrics_upgrade.DEFAULT, "state": "running", "cursor": ids[0], "scanned": 1})
    assert lyrics_upgrade.init_state() == "pending"  # restart mid-scan -> prompt again, cursor kept
    data = (await client.get("/api/lyrics/upgrade")).json()
    assert data["resumable"] and data["cursor"] == ids[0]
    assert (await client.post("/api/lyrics/upgrade/start")).status_code == 200
    data = await _wait_done(client)
    assert data["state"] == "done" and data["scanned"] == 3  # 1 before the restart + 2 after
    assert not (music / "Band" / "Album" / "00.elrc").exists()  # already handled before the restart
    assert (music / "Band" / "Album" / "01.elrc").is_file() and (music / "Band" / "Album" / "02.elrc").is_file()

    r = await client.post("/api/lyrics/upgrade/dismiss")
    assert r.json()["state"] == "dismissed"


async def test_upgrade_blocked_when_lyrics_off(client):
    assert (await client.put("/api/settings", json={"lyrics_mode": "off"})).status_code == 200
    r = await client.post("/api/lyrics/upgrade/start")
    assert r.status_code == 409
    assert (await client.get("/api/lyrics/upgrade")).json()["blocked"]
