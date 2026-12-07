"""File browser API: listing, viewers, disk usage, and deletion with library bookkeeping."""

from __future__ import annotations

import os
import wave

import httpx
import pytest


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
            r = await c.post("/api/auth/setup-admin", json={"username": "admin", "password": "password123"})
            assert r.status_code == 200
            yield c


def _wav(path, title: str) -> None:
    from mutagen.id3 import TIT2, TPE1
    from mutagen.wave import WAVE

    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\x00\x00" * 8000)
    f = WAVE(str(path))
    f.add_tags()
    f.tags.add(TIT2(encoding=3, text=title))
    f.tags.add(TPE1(encoding=3, text="The Artist"))
    f.save()


@pytest.fixture
def library(tmp_env):
    from app.db.models import Item, LibraryTrack, Request
    from app.db.session import session_scope

    music = tmp_env / "music"
    song = music / "The Artist" / "First Album" / "01 Song.wav"
    _wav(song, "Song")
    (song.parent / "01 Song.lrc").write_text("[ar:The Artist]\n[00:01.00]Hello\n[00:02.50]World\n")
    (song.parent / "cover.jpg").write_bytes(b"\xff\xd8\xff\xe0fakejpeg")
    other = music / "The Artist" / "Second_Album" / "Disc 1" / "01 Other.wav"
    _wav(other, "Other")
    (music / "Mix").mkdir()
    os.link(song, music / "Mix" / "The Artist - Song.wav")
    (music / "Mix.m3u8").write_text(
        "#EXTM3U\n#EXTINF:1,The Artist - Song\nThe Artist/First Album/01 Song.wav\n"
        "#EXTINF:1,The Artist - Song\nMix/The Artist - Song.wav\n"
        "#EXTINF:1,The Artist - Other\nThe Artist/Second_Album/Disc 1/01 Other.wav\n"
    )
    with session_scope() as db:
        req = Request(kind="playlist", title="Mix", destination_type="playlist", playlist_folder="Mix")
        db.add(req)
        db.flush()
        db.add(Item(request_id=req.id, spotify_track_id="sp1", title="Song"))
        db.add(LibraryTrack(spotify_track_id="sp1", path="The Artist/First Album/01 Song.wav", title="Song",
                            extra_paths=["Mix/The Artist - Song.wav"]))
        db.add(LibraryTrack(spotify_track_id="sp2", path="The Artist/Second_Album/Disc 1/01 Other.wav",
                            title="Other", extra_paths=[]))
    return music


async def test_listing_and_viewers(client: httpx.AsyncClient, library):
    root = (await client.get("/api/files/list")).json()["entries"]
    kinds = {e["name"]: (e["type"], e["kind"]) for e in root}
    assert kinds == {"Mix": ("dir", "playlist"), "The Artist": ("dir", "artist"), "Mix.m3u8": ("file", "playlist")}
    assert [e["name"] for e in root][:2] == ["Mix", "The Artist"]  # folders first
    artist = next(e for e in root if e["name"] == "The Artist")
    assert artist["files"] == 4 and artist["size"] > 16000

    albums = (await client.get("/api/files/list", params={"path": "The Artist"})).json()["entries"]
    assert {e["name"]: e["kind"] for e in albums} == {"First Album": "album", "Second_Album": "album"}
    disc = (await client.get("/api/files/list", params={"path": "The Artist/Second_Album"})).json()["entries"]
    assert disc[0]["kind"] == "disc"

    files = (await client.get("/api/files/list", params={"path": "The Artist/First Album"})).json()["entries"]
    by_name = {e["name"]: e for e in files}
    assert by_name["01 Song.wav"]["kind"] == "audio"
    assert by_name["01 Song.wav"]["library"]["primary"] is True
    assert by_name["01 Song.lrc"]["kind"] == "lyrics" and by_name["01 Song.lrc"]["library"] is None
    assert by_name["cover.jpg"]["kind"] == "image"
    mix = (await client.get("/api/files/list", params={"path": "Mix"})).json()["entries"]
    assert mix[0]["library"]["primary"] is False

    lrc = (await client.get("/api/files/text", params={"path": "The Artist/First Album/01 Song.lrc"})).json()
    assert "[00:01.00]Hello" in lrc["content"]
    img = await client.get("/api/files/raw", params={"path": "The Artist/First Album/cover.jpg"})
    assert img.status_code == 200 and img.headers["content-type"] == "image/jpeg"
    assert (await client.get("/api/files/raw", params={"path": "The Artist/First Album/01 Song.wav"})).status_code == 400

    meta = (await client.get("/api/files/metadata", params={"path": "The Artist/First Album/01 Song.wav"})).json()
    tags = {t["key"]: t["value"] for t in meta["tags"]}
    assert tags["Title"] == "Song" and tags["Artist"] == "The Artist"
    assert meta["info"]["sample_rate"] == 8000
    assert meta["library"]["spotify_track_id"] == "sp1"

    # path traversal and missing files
    for bad in ("../config/groovarr.db", "The Artist/../../config"):
        assert (await client.get("/api/files/text", params={"path": bad})).status_code == 400
        assert (await client.get("/api/files/list", params={"path": bad})).status_code == 400
    assert (await client.get("/api/files/list", params={"path": "Nope"})).status_code == 404
    # a leading slash is still relative to the music root
    assert (await client.get("/api/files/text", params={"path": "/etc/passwd"})).status_code == 404
    os.symlink("/etc", library / "escape")
    assert (await client.get("/api/files/list", params={"path": "escape"})).status_code == 400
    entry = next(e for e in (await client.get("/api/files/list")).json()["entries"] if e["name"] == "escape")
    assert entry["type"] == "file" and entry["kind"] == "other"  # symlinks are never expanded


async def test_usage(client: httpx.AsyncClient, library):
    u = (await client.get("/api/files/usage")).json()
    assert u["disk"]["total"] > 0 and 0 <= u["disk"]["percent_used"] <= 100
    names = [c["name"] for c in u["children"]]
    assert names[0] == "The Artist"  # largest first
    # the hardlinked copy in Mix/ is only counted once for the library total
    assert u["library"]["bytes"] < u["children"][0]["bytes"] + u["children"][1]["bytes"] + 1000
    a = (await client.get("/api/files/usage", params={"path": "The Artist"})).json()
    assert {c["name"] for c in a["children"]} == {"First Album", "Second_Album"}
    assert all(c["kind"] == "album" for c in a["children"])

    # a folder created after the cached scan still gets a size in the listing
    (library / "New Artist").mkdir()
    (library / "New Artist" / "a.flac").write_bytes(b"x" * 1234)
    root = (await client.get("/api/files/list")).json()["entries"]
    assert next(e for e in root if e["name"] == "New Artist")["size"] == 1234


async def test_delete(client: httpx.AsyncClient, library):
    from sqlalchemy import select

    from app.db.models import Item, LibraryTrack
    from app.db.session import session_scope

    assert (await client.post("/api/files/delete", json={"path": "/"})).status_code == 400
    assert (await client.post("/api/files/delete", json={"path": "../config"})).status_code == 400
    assert (await client.post("/api/files/delete", json={"path": "Missing"})).status_code == 404

    preview = (await client.post("/api/files/delete", json={"path": "The Artist", "dry_run": True})).json()
    assert preview["library_tracks"] == 2 and preview["files"] == 4 and preview["is_dir"]
    assert (library / "The Artist").is_dir()
    # LIKE wildcards in names must not match other folders
    preview = (await client.post("/api/files/delete", json={"path": "The Artist/Second_Album", "dry_run": True})).json()
    assert preview["library_tracks"] == 1

    # the primary copy goes away but a hardlinked playlist copy survives -> record re-pointed
    r = (await client.post("/api/files/delete", json={"path": "The Artist/First Album"})).json()
    assert r["ok"] and r["deleted_files"] == 3 and r["library_removed"] == 0 and r["library_updated"] == 1
    assert r["playlists_updated"] == 1
    assert not (library / "The Artist" / "First Album").exists()
    with session_scope() as db:
        lt = db.scalar(select(LibraryTrack).where(LibraryTrack.spotify_track_id == "sp1"))
        assert lt.path == "Mix/The Artist - Song.wav" and lt.extra_paths == []
    pl = (library / "Mix.m3u8").read_text()
    assert "First Album" not in pl and "Mix/The Artist - Song.wav" in pl and "Second_Album" in pl

    r = (await client.post("/api/files/delete", json={"path": "The Artist"})).json()
    assert r["library_removed"] == 1
    r = (await client.post("/api/files/delete", json={"path": "Mix/The Artist - Song.wav"})).json()
    assert r["library_removed"] == 1 and r["deleted_files"] == 1
    with session_scope() as db:
        assert db.scalar(select(LibraryTrack)) is None
        assert db.scalar(select(Item)).library_track_id is None
    assert (library / "Mix.m3u8").read_text().strip() == "#EXTM3U"
