"""End-to-end flow against the built-in mock services (requires ffmpeg)."""

from __future__ import annotations

import asyncio
import shutil

import httpx
import pytest

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")

ACTIVE = {"pending", "searching", "matching", "downloading", "processing"}


async def wait_settled(c: httpx.AsyncClient, request_id: int, timeout: float = 120) -> list[dict]:
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while loop.time() < end:
        r = (await c.get(f"/api/requests/{request_id}")).json()
        if r["items"] and not any(i["state"] in ACTIVE for i in r["items"]):
            return r["items"]
        await asyncio.sleep(0.5)
    raise AssertionError(f"request {request_id} did not settle: {[(i['title'], i['state']) for i in r['items']]}")


@pytest.fixture
async def client(tmp_env):
    from app.main import create_app

    app = create_app()
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test",
                                     headers={"x-groovarr-request": "1"}, timeout=30) as c:
            yield c


async def test_full_flow(client: httpx.AsyncClient, tmp_env):
    c = client
    # auth: everything but login/setup/health requires a session
    assert (await c.get("/api/queue")).status_code == 401
    assert (await c.get("/api/health")).status_code == 200
    r = await c.post("/api/auth/setup-admin", json={"username": "admin", "password": "password123"})
    assert r.status_code == 200
    assert (await c.post("/api/auth/setup-admin", json={"username": "other", "password": "password123"})).status_code == 409
    # CSRF header required on writes
    assert (await c.post("/api/setup/complete", headers={"x-groovarr-request": "0"})).status_code == 403

    for svc in ("slskd", "navidrome", "spotify"):
        res = (await c.post(f"/api/settings/test/{svc}", json={"overrides": {}})).json()
        assert res["ok"], res
    r = await c.put("/api/settings", json={"library_format": "mp3_320", "search_min_gap": 0, "lyrics_mode": "both"})
    assert r.status_code == 200
    assert (await c.put("/api/settings", json={"folder_pattern": "../{title}"})).status_code == 422
    await c.post("/api/setup/complete")

    from app.services.mock.clients import CATALOG

    pid = next(iter(CATALOG.playlists))
    link = (await c.get("/api/spotify/search", params={"q": f"https://open.spotify.com/playlist/{pid}"})).json()
    assert link == {"link": {"kind": "playlist", "id": pid}}
    pl = (await c.get(f"/api/spotify/playlist/{pid}")).json()
    r = await c.post("/api/requests", json={"kind": "playlist", "spotify_id": pid, "m3u8": "Demo Mix"})
    assert r.status_code == 201
    req = r.json()["request"]
    assert req["total"] == len(pl["tracks"])  # one item per track

    items = await wait_settled(c, req["id"])
    by_title = {i["title"]: i for i in items}
    assert by_title["Rare Bird"]["state"] == "unavailable"
    assert by_title["River Road"]["state"] == "awaiting_approval"
    completed = [i for i in items if i["state"] == "completed"]
    assert len(completed) >= 5

    music = tmp_env / "music"
    track = music / "The Midnight Owls" / "Night Flight" / "02 Silver Lining.mp3"
    assert track.is_file()
    assert (track.parent / "cover.jpg").is_file()
    assert track.with_suffix(".lrc").is_file() and not track.with_suffix(".elrc").exists()
    # word-synced lyrics become .elrc (replacing .lrc); the embedded tag stays plain line-synced LRC
    elrcs = list(music.rglob("*.elrc"))
    assert elrcs, "expected at least one word-synced track (mock titles with len % 4 == 0)"
    for e in elrcs:
        assert "<" in e.read_text() and not e.with_suffix(".lrc").exists()
    m3u = (music / "Demo Mix.m3u8").read_text()
    assert "The Midnight Owls/Night Flight/02 Silver Lining.mp3" in m3u and not m3u.count("/music/")
    # originals removed from /downloads
    assert not [p for p in (tmp_env / "downloads").rglob("*") if p.is_file()]

    from mutagen.id3 import ID3

    tags = ID3(str(track))
    assert tags["TIT2"].text == ["Silver Lining"]
    assert tags["TXXX:SPOTIFY_TRACK_ID"].text
    assert tags.getall("APIC") and tags.getall("USLT")

    # album grouping: tracks from the same album came from the same user folder
    d1 = (await c.get(f"/api/queue/{by_title['Silver Lining']['id']}")).json()
    d2 = (await c.get(f"/api/queue/{by_title['Owl Song']['id']}")).json()
    assert any("album folder" in (h["detail"] or "") for h in d1["history"])
    assert d1["downloads"][0]["username"] == d2["downloads"][0]["username"]

    # approvals: approve the best candidate for River Road
    appr = (await c.get("/api/approvals")).json()["items"]
    rr = next(i for i in appr if i["title"] == "River Road")
    assert rr["candidates"] and 40 <= rr["candidates"][0]["score"] < 80
    assert (await c.post(f"/api/approvals/{rr['id']}/approve", json={"candidate_id": rr["candidates"][0]["id"]})).status_code == 200

    # unavailable -> watch
    assert (await c.post(f"/api/queue/{by_title['Rare Bird']['id']}/watch")).json()["ok"]
    wanted = (await c.get("/api/wanted")).json()["items"]
    assert any(i["title"] == "Rare Bird" and i["state"] == "watching" for i in wanted)

    items = await wait_settled(c, req["id"])
    assert {i["title"]: i["state"] for i in items}["River Road"] == "completed"

    # already-in-library detection: re-requesting does not download again;
    # Rare Bird (watching) and Coyote Moon (awaiting approval) are still queued: not added twice
    r = await c.post("/api/requests", json={"kind": "playlist", "spotify_id": pid})
    assert r.json()["skipped_in_queue"] == 2
    items2 = await wait_settled(c, r.json()["request"]["id"])
    done_again = [i for i in items2 if i["state"] == "completed"]
    assert len(done_again) >= 6
    assert all("Already in library" in (i["note"] or "") for i in done_again)
    detail = (await c.get(f"/api/queue/{done_again[0]['id']}")).json()
    assert not detail["downloads"]

    # library and tasks endpoints
    lib = (await c.get("/api/library")).json()
    assert lib["stats"]["total"] >= 6
    tasks = (await c.get("/api/tasks")).json()["tasks"]
    assert {t["name"] for t in tasks} >= {"watch_retries", "library_reconcile", "lyrics_recheck", "db_backup"}
    assert (await c.post("/api/tasks/library_reconcile/run")).status_code == 200


async def test_slskd_outage_pauses_without_failures(client: httpx.AsyncClient, tmp_env):
    c = client
    await c.post("/api/auth/setup-admin", json={"username": "admin", "password": "password123"})
    await c.put("/api/settings", json={"search_min_gap": 0})
    await c.post("/api/mock/slskd", json={"up": False})
    for _ in range(40):
        h = (await c.get("/api/status")).json()["health"]["services"]["slskd"]
        if h["status"] == "down":
            break
        await asyncio.sleep(0.25)
    assert h["status"] == "down"

    from app.services.mock.clients import CATALOG

    album = next(a for a in CATALOG.albums.values() if a["name"] == "Neon Hearts")
    r = await c.post("/api/requests", json={"kind": "album", "spotify_id": album["id"]})
    rid = r.json()["request"]["id"]
    await asyncio.sleep(4)
    items = (await c.get(f"/api/requests/{rid}")).json()["items"]
    assert items and all(i["state"] == "pending" for i in items)  # paused, not failed

    await c.post("/api/mock/slskd", json={"up": True})
    items = await wait_settled(c, rid)
    assert all(i["state"] == "completed" for i in items)


async def test_peer_enqueue_500_fails_candidate_not_slskd(client: httpx.AsyncClient, tmp_env):
    """slskd answering one enqueue with HTTP 500 must not mark slskd down and stall the queue."""
    c = client
    await c.post("/api/auth/setup-admin", json={"username": "admin", "password": "password123"})
    await c.put("/api/settings", json={"search_min_gap": 0})

    from app.core.context import get_ctx
    from app.services.mock.clients import CATALOG

    get_ctx().mocks["slskd"].refusing_users.add("mockuser_flac")
    album = next(a for a in CATALOG.albums.values() if a["name"] == "Neon Hearts")
    r = await c.post("/api/requests", json={"kind": "album", "spotify_id": album["id"]})
    rid = r.json()["request"]["id"]
    items = await wait_settled(c, rid)
    assert all(i["state"] == "completed" for i in items)  # fell back to the next peer
    h = (await c.get("/api/status")).json()["health"]["services"]["slskd"]
    assert h["status"] == "up"


async def test_login_rate_limit(client: httpx.AsyncClient):
    c = client
    await c.post("/api/auth/setup-admin", json={"username": "admin", "password": "password123"})
    c.cookies.clear()
    codes = [(await c.post("/api/auth/login", json={"username": "admin", "password": "wrong"})).status_code
             for _ in range(6)]
    assert codes[:5] == [401] * 5 and codes[5] == 429


async def test_playlist_folder_copy_and_upgrade(client: httpx.AsyncClient, tmp_env):
    c = client
    await c.post("/api/auth/setup-admin", json={"username": "admin", "password": "password123"})
    await c.put("/api/settings", json={"search_min_gap": 0, "library_format": "keep", "spectral_check": True})

    from app.services.mock.clients import CATALOG

    album = next(a for a in CATALOG.albums.values() if a["name"] == "Neon Hearts")
    first, second = album["tracks"]["items"][0], album["tracks"]["items"][1]
    # 1) one track into the default layout
    r = await c.post("/api/requests", json={"kind": "track", "spotify_id": first["id"]})
    items = await wait_settled(c, r.json()["request"]["id"])
    assert items[0]["state"] == "completed"
    music = tmp_env / "music"
    original = music / "Lena Vos" / "Neon Hearts" / "01 Neon Hearts.flac"
    assert original.is_file()  # FLAC kept, passed the spectral check

    # 2) both tracks into a playlist folder with copy-into-folder and an m3u8
    r = await c.post("/api/requests", json={
        "kind": "album", "spotify_id": album["id"], "track_ids": [first["id"], second["id"]],
        "destination": {"type": "playlist", "playlist_folder": "Road Trip"},
        "m3u8": "Road Trip", "copy_into_folder": True,
    })
    items = await wait_settled(c, r.json()["request"]["id"])
    assert all(i["state"] == "completed" for i in items)
    linked = music / "Road Trip" / "Lena Vos - Neon Hearts.flac"
    fresh = music / "Road Trip" / "Lena Vos - Static Love.flac"
    assert linked.is_file() and linked.stat().st_ino == original.stat().st_ino  # hardlink, one physical copy
    assert fresh.is_file()
    assert not (music / "Lena Vos" / "Neon Hearts" / "02 Static Love.flac").exists()  # lives only in the folder
    m3u = (music / "Road Trip.m3u8").read_text().splitlines()
    assert [ln for ln in m3u if not ln.startswith("#")] == [
        "Road Trip/Lena Vos - Neon Hearts.flac", "Road Trip/Lena Vos - Static Love.flac"]
    note = next(i for i in items if i["title"] == "Neon Hearts")["note"]
    assert "hardlinked" in note or "copied" in note

    # 3) re-download / upgrade an existing completed item
    item_id = next(i for i in items if i["title"] == "Static Love")["id"]
    assert (await c.post(f"/api/queue/{item_id}/redownload")).status_code == 200
    rid = r.json()["request"]["id"]
    items = await wait_settled(c, rid)
    detail = (await c.get(f"/api/queue/{item_id}")).json()
    assert detail["state"] == "completed" and len(detail["downloads"]) == 2
    assert fresh.is_file()
