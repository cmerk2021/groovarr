"""Discover: taste profile weighting, candidate dedupe, dismissals, skip-owned, and the daily run."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.core.config import AppSettings
from app.db.models import Item, LibraryTrack, RecCandidate, Request
from app.db.session import init_engine, session_scope


@pytest.fixture
def db(tmp_path):
    from app.db.migrate import upgrade_to_head

    path = tmp_path / "t.db"
    upgrade_to_head(path)
    init_engine(path)
    return path


def _own(db, tid: str, artist: str, album: str = "Alb", album_id: str | None = None, artist_id: str | None = None,
         artists: list[str] | None = None, artist_ids: list[str] | None = None, item: bool = True) -> None:
    with session_scope() as s:
        lt = LibraryTrack(spotify_track_id=tid, spotify_album_id=album_id, path=f"{artist}/{album}/{tid}.mp3",
                          title=tid, artist=", ".join(artists or [artist]), album=album, album_artist=artist)
        s.add(lt)
        s.flush()
        if item:
            req = Request(kind="track", title=tid)
            s.add(req)
            s.flush()
            s.add(Item(request_id=req.id, state="completed", spotify_track_id=tid, spotify_album_id=album_id,
                       title=tid, artists=artists or [artist], artist_ids=artist_ids or ([artist_id] if artist_id else []),
                       album=album, album_artist=artist, library_track_id=lt.id))


def test_taste_profile_weights_by_owned_tracks(db):
    from app.services.discover import taste_profile

    for i in range(6):
        _own(db, f"a{i}", "Radiohead", artist_id="RH")
    for i in range(2):
        _own(db, f"b{i}", "Bjork", artist_id="BJ")
    _own(db, "c0", "Tom Waits", item=False)  # adopted file: falls back to the tag string
    with session_scope() as s:
        prof = taste_profile(s)
    assert [a.name for a in prof] == ["Radiohead", "Bjork", "Tom Waits"]
    assert prof[0].spotify_artist_id == "RH" and prof[2].spotify_artist_id is None
    assert sum(a.weight for a in prof) == pytest.approx(1.0)
    assert prof[0].weight == pytest.approx(6 / 9)
    assert prof[0].weight > prof[1].weight > prof[2].weight


def test_taste_profile_featured_artists_count_less_and_missing_files_ignored(db):
    from app.services.discover import taste_profile

    _own(db, "t1", "Main", artists=["Main", "Guest"], artist_ids=["M", "G"])
    _own(db, "t2", "Gone", artist_id="X")
    with session_scope() as s:
        s.query(LibraryTrack).filter_by(spotify_track_id="t2").update({"status": "missing"})
    with session_scope() as s:
        prof = {a.name: a for a in taste_profile(s)}
    assert set(prof) == {"Main", "Guest"}
    assert prof["Main"].tracks == 1.0 and prof["Guest"].tracks == 0.25


def test_aggregate_dedupes_sums_scores_and_skips_owned_and_dismissed():
    from app.services.discover import TasteArtist, aggregate_artist_candidates

    a = TasteArtist("Radiohead", "RH", 6, 0.75)
    b = TasteArtist("Bjork", "BJ", 2, 0.25)
    sim_a = [{"mbid": "m1", "name": "Portishead", "score": 0.8}, {"mbid": "m2", "name": "Thom Yorke", "score": 0.9},
             {"mbid": "m3", "name": "Bjork", "score": 1.0}, {"mbid": "m4", "name": "Blocked", "score": 1.0}]
    sim_b = [{"mbid": "m1", "name": "Portishead", "score": 0.5}, {"mbid": "", "name": "PORTISHEAD", "score": 0.5},
             {"mbid": "m5", "name": "Goldfrapp", "score": 0.9}]
    out = aggregate_artist_candidates([(a, sim_a), (b, sim_b)], owned_names={"bjork"}, dismissed_names={"blocked"})
    names = [c.name for c in out]
    assert names.count("Portishead") == 1  # same mbid / same normalized name collapse
    assert "Bjork" not in names and "Blocked" not in names  # owned + dismissed are dropped
    port = next(c for c in out if c.name == "Portishead")
    assert port.score == pytest.approx(0.75 * 0.8 + 0.25 * 0.5 + 0.25 * 0.5)
    assert port.reason_artist == "Radiohead"  # the seed that contributed most
    assert out[0].name == "Portishead"  # strongest first


def _rec(s, kind, sid, name, **kw):
    s.add(RecCandidate(kind=kind, spotify_id=sid, name=name, reason="Because you have X", score=kw.pop("score", 1.0), **kw))


def test_visible_recommendations_skip_owned_and_respect_dismissals(db):
    from app.services import discover

    _own(db, "o1", "Owned Artist", album="Owned Album", album_id="ALB_OWNED", artist_id="ART_OWNED")
    with session_scope() as s:
        _rec(s, "artist", "ART_OWNED", "Owned Artist", score=9)
        _rec(s, "artist", "ART_NEW", "New Artist", score=5)
        _rec(s, "artist", "ART_NAME", "owned   ARTIST", score=4)  # owned by name even with another id
        _rec(s, "album", "ALB_OWNED", "Owned Album", subtitle="Owned Artist", spotify_artist_id="ART_OWNED", score=8)
        _rec(s, "album", "ALB_DELUXE", "Owned Album (Deluxe Edition)", subtitle="Owned Artist", score=7)
        _rec(s, "album", "ALB_NEW", "Fresh Album", subtitle="New Artist", spotify_artist_id="ART_NEW", score=3)
        _rec(s, "album", "ALB_BY_DISMISSED", "Other", subtitle="Meh", spotify_artist_id="ART_MEH", score=2)
        _rec(s, "artist", "ART_MEH", "Meh", score=1)
    with session_scope() as s:
        recs, total = discover.visible_recommendations(s)
    assert [r.spotify_id for r in recs] == ["ART_NEW", "ALB_NEW", "ALB_BY_DISMISSED", "ART_MEH"]
    assert total == 4

    with session_scope() as s:
        meh = s.query(RecCandidate).filter_by(spotify_id="ART_MEH").one()
        assert discover.dismiss(s, meh.id) and discover.dismiss(s, meh.id)  # idempotent
        assert not discover.dismiss(s, 99999)
    with session_scope() as s:
        recs, _ = discover.visible_recommendations(s)
        assert [r.spotify_id for r in recs] == ["ART_NEW", "ALB_NEW"]  # their album goes too
        assert [r.spotify_id for r in discover.visible_recommendations(s, kind="album")[0]] == ["ALB_NEW"]
        assert [r.spotify_id for r in discover.visible_recommendations(s, q="fresh")[0]] == ["ALB_NEW"]
        assert discover.dismissal_count(s) == 1
        discover.reset_dismissals(s)
    with session_scope() as s:
        assert len(discover.visible_recommendations(s)[0]) == 4


class FakeSpotify:
    """Stands in for SpotifyService: records calls and the lane (background) they used."""

    def __init__(self, known: dict[str, dict]):
        self.known, self.calls = known, []

    async def search(self, q, types="artist,album,track", limit=10, *, background=False):
        self.calls.append((q, types, background))
        out = {"artists": [], "albums": [], "tracks": []}
        for key, obj in self.known.items():
            if key in q:
                out["artists" if types == "artist" else "albums"].append(obj)
        return out


class FakeLB:
    def __init__(self):
        self.similar = {"mbid-rh": [{"mbid": "mbid-port", "name": "Portishead", "score": 0.9},
                                    {"mbid": "mbid-ghost", "name": "Unresolvable Band", "score": 0.8},
                                    {"mbid": "mbid-own", "name": "Radiohead", "score": 1.0}]}
        self.calls = 0

    async def similar_artists(self, mbid, limit=20):
        self.calls += 1
        return self.similar.get(mbid, [])

    async def top_release_groups(self, mbid, limit=3):
        return [{"mbid": "g", "title": "Dummy", "listens": 5}] if mbid == "mbid-port" else []

    async def aclose(self): ...


class FakeMB:
    async def search_artist(self, name):
        return [{"mbid": "mbid-rh" if name == "Radiohead" else f"mbid-{name.lower()}", "name": name, "score": 100}]

    async def release_groups(self, mbid, limit=5):
        return []

    async def aclose(self): ...


async def test_run_discover_resolves_discards_and_caches(db):
    from app.services import discover
    from app.tasks.scheduler import TaskLog

    for i in range(3):
        _own(db, f"r{i}", "Radiohead", artist_id="RH")
    port = {"id": "SP_PORT", "name": "Portishead", "image": "http://img/p"}
    dummy = {"id": "SP_DUMMY", "name": "Dummy", "image": "http://img/d", "artists": [{"id": "SP_PORT", "name": "Portishead"}]}
    sp = FakeSpotify({"Portishead": port, "Dummy": dummy})
    ctx = SimpleNamespace(
        upgrade_error=None, settings=SimpleNamespace(current=AppSettings(discover_enabled=True)),
        health=SimpleNamespace(is_up=lambda n: True), spotify=sp,
    )
    msg = await discover.run_discover(ctx, TaskLog("discover_refresh"), FakeLB(), FakeMB(), batch_pause=0)
    assert "cached 2" in msg
    with session_scope() as s:
        rows = {(r.kind, r.spotify_id): r for r in s.query(RecCandidate)}
    assert set(rows) == {("artist", "SP_PORT"), ("album", "SP_DUMMY")}  # unresolvable + owned were discarded
    assert rows[("artist", "SP_PORT")].reason == "Because you have Radiohead"
    assert rows[("album", "SP_DUMMY")].subtitle == "Portishead" and rows[("album", "SP_DUMMY")].spotify_artist_id == "SP_PORT"
    assert sp.calls and all(bg for _, _, bg in sp.calls)  # every Spotify call used the low-priority lane

    # a second run with the artist dismissed does not bring it back and never resolves it again
    with session_scope() as s:
        discover.dismiss(s, rows[("artist", "SP_PORT")].id)
    sp.calls.clear()
    await discover.run_discover(ctx, TaskLog("discover_refresh"), FakeLB(), FakeMB(), batch_pause=0)
    assert not any("Portishead" in q and t == "artist" for q, t, _ in sp.calls)


async def test_run_discover_is_inert_unless_enabled(db):
    from app.services import discover
    from app.tasks.scheduler import TaskLog

    lb = FakeLB()
    ctx = SimpleNamespace(upgrade_error=None, settings=SimpleNamespace(current=AppSettings()),
                          health=SimpleNamespace(is_up=lambda n: True), spotify=FakeSpotify({}))
    assert await discover.run_discover(ctx, TaskLog("x"), lb, FakeMB()) == "skipped"
    assert lb.calls == 0


async def test_spotify_background_lane_waits_for_user_calls():
    import asyncio

    from app.services.spotify import SpotifyService

    order: list[str] = []

    class Api:
        async def get(self, path, params=None):
            order.append(f"start:{(params or {}).get('q')}")
            await asyncio.sleep(0.05)
            order.append(f"end:{(params or {}).get('q')}")
            return {"artists": {"items": []}, "albums": {"items": []}, "tracks": {"items": []}}

    import pathlib
    import tempfile

    from app.db.migrate import upgrade_to_head

    p = pathlib.Path(tempfile.mkdtemp()) / "s.db"
    upgrade_to_head(p)
    init_engine(p)
    sp = SpotifyService(Api())  # type: ignore[arg-type]
    user = asyncio.create_task(sp.search("user", "artist"))
    await asyncio.sleep(0)  # let the user call get in flight
    bg = asyncio.create_task(sp.search("background", "artist", background=True))
    await asyncio.gather(bg, user)
    assert order.index("end:user") < order.index("start:background")


def test_pick_seeds_spreads_beyond_the_heaviest_artists():
    import random

    from app.services.discover import TasteArtist, pick_seeds

    prof = [TasteArtist("Big1", None, 200), TasteArtist("Big2", None, 150)] + [
        TasteArtist(f"Small{i}", None, 3) for i in range(40)
    ]
    seeds = pick_seeds(prof, max_seeds=12, top=2, rng=random.Random(1))
    assert len(seeds) == 12 and [s.name for s in seeds[:2]] == ["Big1", "Big2"]
    assert len({s.name for s in seeds}) == 12
    assert sum(s.weight for s in seeds) == pytest.approx(1.0)
    assert seeds[0].weight < 0.25  # sqrt damping: one huge artist no longer dominates


def test_cap_per_seed_and_diversify_prefer_albums_and_variety():
    from app.services.discover import ArtistCandidate, cap_per_seed, diversify

    cands = [ArtistCandidate("", f"A{i}", 10 - i, "Seed1" if i < 6 else "Seed2") for i in range(8)]
    capped = cap_per_seed(cands, cap=2, limit=10)
    assert [c.name for c in capped] == ["A0", "A1", "A6", "A7"]

    recs = [{"kind": "artist", "name": f"Art{i}", "subtitle": None, "score": 10.0, "reason_artist": "S1"} for i in range(4)]
    recs += [{"kind": "album", "name": f"Alb{i}", "subtitle": f"X{i}", "score": 5.0, "reason_artist": f"S{i % 3}"}
             for i in range(8)]
    out = diversify(recs)
    assert [r["kind"] for r in out[:6]] == ["album", "album", "artist"] * 2
    assert out[0]["reason_artist"] != out[1]["reason_artist"]
