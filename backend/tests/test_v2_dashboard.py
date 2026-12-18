"""Dashboard aggregation with stale-service fallbacks, plus the v2 API surface and upgrade flags."""

from __future__ import annotations

import time

import httpx
import pytest

from app.services.dashboard import External, NAVIDROME_KEYS, STALE_AFTER
from app.services.errors import ServiceUnavailable


def test_external_view_fresh_then_stale_keeps_last_value():
    ext = External()
    now = 1_000_000.0
    assert ext.view(NAVIDROME_KEYS, now)["stale"] is False  # never fetched is not "stale", just empty
    ext.ok({"total_songs": 1234, "last_scan": "2026-12-01T00:00:00Z", "scanning": False}, now)
    v = ext.view(NAVIDROME_KEYS, now + 10)
    assert v["total_songs"] == 1234 and v["stale"] is False and v["updated_at"].endswith("Z")
    ext.fail("navidrome is not reachable")  # service went away: keep the number, flag it
    v = ext.view(NAVIDROME_KEYS, now + 20)
    assert v["total_songs"] == 1234 and v["stale"] is True
    ext.ok({"total_songs": 1300, "last_scan": None, "scanning": True}, now + 30)
    assert ext.view(NAVIDROME_KEYS, now + 31)["stale"] is False
    # also stale when refreshes simply stop arriving
    assert ext.view(NAVIDROME_KEYS, now + 30 + STALE_AFTER + 1)["stale"] is True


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
            c.app_ = app  # type: ignore[attr-defined]
            yield c


async def test_dashboard_aggregates_and_falls_back_when_services_fail(client):
    from app.core.context import get_ctx
    from app.db.models import Item, LibraryTrack, Request
    from app.db.session import session_scope

    assert (await client.get("/api/dashboard")).status_code == 401
    assert (await client.post("/api/auth/setup-admin", json={"username": "admin", "password": "password123"})).status_code == 200
    ctx = get_ctx()

    # empty library: zeros, no demo data
    d = (await client.get("/api/dashboard")).json()
    assert d["library"] == {"tracks": 0, "albums": 0, "artists": 0, "disk_bytes": None}
    assert d["queue"]["active"] == 0 and d["attention"] == [] and d["live"] == []
    assert d["discover"]["enabled"] is False and d["discover"]["items"] == []

    with session_scope() as db:
        for i, (artist, album) in enumerate([("A", "X"), ("A", "X"), ("B", "Y")]):
            db.add(LibraryTrack(spotify_track_id=f"t{i}", spotify_album_id=f"al{album}", path=f"{i}.mp3", title=f"t{i}",
                                artist=artist, album=album, album_artist=artist))
        db.add(LibraryTrack(spotify_track_id="gone", path="gone.mp3", title="gone", artist="C", album="Z",
                            album_artist="C", status="missing"))
        req = Request(kind="track", title="r")
        db.add(req)
        db.flush()
        for state in ("failed", "awaiting_approval", "downloading", "unavailable", "completed"):
            db.add(Item(request_id=req.id, state=state, spotify_track_id=f"i{state}", title=state, artists=["Z"],
                        progress=50.0 if state == "downloading" else 0.0))
    ctx.dashboard._cached = None
    d = (await client.get("/api/dashboard")).json()
    assert d["library"]["tracks"] == 3 and d["library"]["albums"] == 2 and d["library"]["artists"] == 2
    assert d["queue"]["pending_approvals"] == 1 and d["queue"]["active"] == 1
    assert [x["state"] for x in d["live"]] == ["downloading"] and d["live"][0]["progress"] == 0.5
    kinds = sorted(a["kind"] for a in d["attention"])
    assert kinds == ["awaiting_approval", "failed", "missing", "unavailable"]
    assert d["attention_counts"]["missing"] == 1

    # external numbers: first refresh succeeds ...
    async def nd_stats():
        return {"total_songs": 4321, "last_scan": "2026-12-16T01:02:03Z", "scanning": False}

    ctx.navidrome.stats = nd_stats  # type: ignore[method-assign]
    ctx.health.services["navidrome"].status = "up"
    ctx.health.services["slskd"].status = "up"
    await ctx.dashboard.refresh_external()
    d = (await client.get("/api/dashboard")).json()
    assert d["navidrome"]["total_songs"] == 4321 and d["navidrome"]["stale"] is False
    assert d["slskd"]["share_status"] == "ok"

    # ... then the service dies: the last known value is served, flagged stale, and the request never waits on it
    async def dead():
        raise ServiceUnavailable("navidrome", "connection refused")

    ctx.navidrome.stats = dead  # type: ignore[method-assign]
    await ctx.dashboard.refresh_external()
    t0 = time.monotonic()
    d = (await client.get("/api/dashboard")).json()
    assert time.monotonic() - t0 < 1
    assert d["navidrome"]["total_songs"] == 4321 and d["navidrome"]["stale"] is True
    assert d["navidrome"]["updated_at"] is not None

    # service reported down by the health monitor: skipped without calling it, still stale
    ctx.health.services["navidrome"].status = "down"
    await ctx.dashboard.refresh_external()
    assert (await client.get("/api/dashboard")).json()["navidrome"]["stale"] is True


async def test_v2_api_surface_flags_about_and_discover(client):
    from app.core.context import get_ctx

    r = (await client.get("/api/auth/status")).json()
    assert r["flags"] is None and r["upgrade_error"] is None and r["app_version"] == "2.0.0"
    await client.post("/api/auth/setup-admin", json={"username": "admin", "password": "password123"})
    # a brand-new v2 install is not shown the "Welcome to v2" intro
    assert (await client.get("/api/auth/status")).json()["flags"] == {"v2_intro_seen": True, "v2_wizard_done": True}
    r = await client.put("/api/auth/flags", json={"v2_intro_seen": False})
    assert r.json()["flags"]["v2_intro_seen"] is False

    about = (await client.get("/api/about")).json()
    assert about["app_version"] == "2.0.0" and about["schema_version"] == 2 and about["schema_revision"] == "0002_v2"
    assert about["first_v2_start"]

    # settings: new keys exist with inert defaults; existing ones untouched
    st = (await client.get("/api/settings")).json()
    assert st["settings"]["discover_enabled"] is False and st["defaults"]["dashboard_discover_count"] == 12
    assert st["settings"]["library_format"] == "keep"

    d = (await client.get("/api/discover")).json()
    assert d["enabled"] is False and d["items"] == []
    ctx = get_ctx()
    tasks = {t["name"]: t for t in (await client.get("/api/tasks")).json()["tasks"]}
    assert "discover_refresh" in tasks and tasks["discover_refresh"]["interval_seconds"] == 86400
    assert (await client.post("/api/discover/999/dismiss")).status_code == 404
    assert ctx.upgrade_error is None


async def test_failed_upgrade_runs_on_old_schema_with_banner(tmp_env, monkeypatch):
    """A v1.1 database whose v2 migration fails keeps working (restored) and shows an error banner."""
    from alembic import command

    from app.core import config
    from app.db import migrate

    monkeypatch.setenv("GROOVARR_DISABLE_WORKERS", "true")
    config.reset_env()
    env = config.get_env()
    command.upgrade(migrate.alembic_config(env.db_path), "0001_initial")
    monkeypatch.setattr(migrate, "upgrade_to_head", lambda p: (_ for _ in ()).throw(RuntimeError("nope")))
    import app.main as main

    monkeypatch.setattr(main, "safe_upgrade", migrate.safe_upgrade)
    app = main.create_app()
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test",
                                     headers={"x-groovarr-request": "1"}, timeout=30) as c:
            s = (await c.get("/api/auth/status")).json()
            assert "restored" in s["upgrade_error"]
            assert (await c.post("/api/auth/setup-admin", json={"username": "admin", "password": "password123"})).status_code == 200
            assert (await c.get("/api/auth/status")).json()["flags"]["v2_intro_seen"] is True  # no nagging
            assert (await c.get("/api/dashboard")).status_code == 200
            assert (await c.get("/api/discover")).json()["enabled"] is False
            assert (await c.post("/api/discover/refresh")).status_code == 503
            assert (await c.get("/api/about")).json()["upgrade_error"]
            assert (await c.get("/api/queue")).status_code == 200  # v1 features keep working
    assert migrate.current_revision(env.db_path) == "0001_initial"
    assert list(env.backups_dir.glob("pre-v2-*.db"))


async def test_discover_end_to_end_against_mock_services(client):
    """Enable Discover -> the task builds suggestions from mocked ListenBrainz/MusicBrainz and the mock Spotify."""
    import asyncio

    from app.core.context import get_ctx
    from app.db.models import LibraryTrack
    from app.db.session import session_scope

    await client.post("/api/auth/setup-admin", json={"username": "admin", "password": "password123"})
    ctx = get_ctx()
    ctx.health.services["spotify"].status = "up"
    with session_scope() as db:
        for i in range(3):
            db.add(LibraryTrack(spotify_track_id=f"own{i}", path=f"o{i}.mp3", title=f"o{i}", artist="The Midnight Owls",
                                album="Night Flight", album_artist="The Midnight Owls"))
    assert (await client.post("/api/discover/refresh")).status_code == 200  # disabled: runs but does nothing
    for _ in range(50):
        if not ctx.scheduler.running:
            break
        await asyncio.sleep(0.1)
    assert (await client.get("/api/discover")).json()["items"] == []

    assert (await client.put("/api/settings", json={"discover_enabled": True, "discover_refresh_hours": 12})).status_code == 200
    for _ in range(100):  # enabling kicks the task off by itself
        await asyncio.sleep(0.2)
        d = (await client.get("/api/discover")).json()
        if d["items"] and not ctx.scheduler.running:
            break
    names = {(i["kind"], i["name"]) for i in d["items"]}
    assert ("artist", "Lena Vos") in names and ("artist", "Copper Canyon") in names
    assert ("album", "Dust & Gold") in names or ("album", "Neon Hearts") in names
    assert all(i["reason"] == "Because you have The Midnight Owls" for i in d["items"])
    assert ("artist", "The Midnight Owls") not in names  # already owned
    tasks = {t["name"]: t for t in (await client.get("/api/tasks")).json()["tasks"]}
    assert tasks["discover_refresh"]["interval_seconds"] == 12 * 3600

    dash = (await client.get("/api/dashboard")).json()["discover"]
    assert dash["enabled"] and dash["items"]
    # dismiss one: gone from both views
    victim = d["items"][0]
    assert (await client.post(f"/api/discover/{victim['id']}/dismiss")).status_code == 200
    ctx.dashboard._cached = None
    assert victim["id"] not in [i["id"] for i in (await client.get("/api/discover")).json()["items"]]
    assert victim["id"] not in [i["id"] for i in (await client.get("/api/dashboard")).json()["discover"]["items"]]
    assert (await client.get("/api/discover")).json()["dismissed_count"] == 1
    assert (await client.post("/api/discover/dismissals/reset")).json()["reset"] == 1
