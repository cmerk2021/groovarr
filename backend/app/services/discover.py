"""Recommendations: taste profile, candidate generation (ListenBrainz + MusicBrainz) and the cache.

Design:
  * The *taste profile* weights each artist by how many of their tracks the user owns.
  * A slow daily task turns the top of the profile into candidate artists/albums using
    ListenBrainz (similar artists, top release groups) and MusicBrainz (artist ids, release
    groups), then resolves candidates back to Spotify in small, low-priority batches.
    Spotify stays the source of truth: unresolvable candidates are discarded.
  * Only resolved results are cached (``rec_candidates``). Pages read the cache and never
    call an external API. Ownership and dismissals are re-applied on every read.
"""

from __future__ import annotations

import asyncio
import math
import random
import uuid
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.core.state_machine import ACTIVE_STATES, ItemState, LibraryStatus
from app.db.models import Item, LibraryTrack, MbArtistCache, RecCandidate, RecDismissal, utcnow
from app.db.session import session_scope
from app.services import meta
from app.services.errors import ServiceError, ServiceUnavailable
from app.services.spotify import edition_key
from app.utils.normalize import normalize

if TYPE_CHECKING:
    from app.core.context import AppContext
    from app.services.listenbrainz import ListenBrainzApi
    from app.services.musicbrainz import MusicBrainzApi
    from app.tasks.scheduler import TaskLog

log = get_logger("discover")

SECONDARY_ARTIST_WEIGHT = 0.25  # a featured artist counts for a quarter of a track
PROGRESS_KEY = "discover_progress"
LAST_RUN_KEY = "discover_last_run"
MB_CACHE_TTL = timedelta(days=90)


# ------------------------------------------------------------------ taste profile

@dataclass
class TasteArtist:
    name: str
    spotify_artist_id: str | None
    tracks: float  # (fractional) number of owned tracks
    weight: float = 0.0  # share of the whole profile, sums to 1.0


def taste_profile(db: Session) -> list[TasteArtist]:
    """Artists weighted by how many of their tracks the user owns, heaviest first.

    Spotify ids come from the queue items the library tracks were created from; tracks
    that were adopted without an item fall back to the artist string in the tags.
    """
    lib = db.execute(
        select(LibraryTrack.spotify_track_id, LibraryTrack.artist)
        .where(LibraryTrack.status == LibraryStatus.PRESENT.value)
    ).all()
    if not lib:
        return []
    owned = {r[0] for r in lib}
    by_track: dict[str, tuple[list[Any], list[Any]]] = {}
    for tid, artists, ids in db.execute(
        select(Item.spotify_track_id, Item.artists, Item.artist_ids)
        .where(Item.spotify_track_id.in_(owned)).order_by(Item.id)
    ):
        by_track[tid] = (list(artists or []), list(ids or []))

    acc: dict[str, TasteArtist] = {}

    def add(name: str, sid: str | None, amount: float) -> None:
        key = normalize(name)
        if not key:
            return
        cur = acc.get(key)
        if cur is None:
            acc[key] = TasteArtist(name=name, spotify_artist_id=sid, tracks=amount)
        else:
            cur.tracks += amount
            cur.spotify_artist_id = cur.spotify_artist_id or sid

    for tid, artist_str in lib:
        artists, ids = by_track.get(tid, ([], []))
        if not artists:
            artists = [a.strip() for a in (artist_str or "").split(", ") if a.strip()]
            ids = []
        for i, name in enumerate(artists):
            add(str(name), ids[i] if i < len(ids) else None, 1.0 if i == 0 else SECONDARY_ARTIST_WEIGHT)
    total = sum(a.tracks for a in acc.values())
    out = sorted(acc.values(), key=lambda a: (-a.tracks, a.name.lower()))
    for a in out:
        a.weight = a.tracks / total if total else 0.0
    return out


@dataclass
class Owned:
    artist_ids: set[str] = field(default_factory=set)
    artist_names: set[str] = field(default_factory=set)
    album_ids: set[str] = field(default_factory=set)
    album_keys: set[tuple[str, str]] = field(default_factory=set)  # (artist, edition-collapsed album)


def owned_sets(db: Session) -> Owned:
    o = Owned()
    for a in taste_profile(db):
        o.artist_names.add(normalize(a.name))
        if a.spotify_artist_id:
            o.artist_ids.add(a.spotify_artist_id)
    for album_id, album, album_artist in db.execute(
        select(LibraryTrack.spotify_album_id, LibraryTrack.album, LibraryTrack.album_artist)
        .where(LibraryTrack.status == LibraryStatus.PRESENT.value)
    ):
        if album_id:
            o.album_ids.add(album_id)
        if album:
            o.album_keys.add((normalize(album_artist), edition_key(album)))
    # albums already requested and still in flight count as "have it" for suggestion purposes
    active = [s.value for s in ACTIVE_STATES] + [ItemState.AWAITING_APPROVAL.value]
    o.album_ids.update(
        r[0] for r in db.execute(
            select(Item.spotify_album_id).where(Item.state.in_(active), Item.spotify_album_id.is_not(None)).distinct()
        )
    )
    return o


# ------------------------------------------------------------------ candidates (pure logic)

@dataclass
class ArtistCandidate:
    mbid: str
    name: str
    score: float
    reason_artist: str
    contributions: dict[str, float] = field(default_factory=dict)  # seed name -> score contribution


def aggregate_artist_candidates(
    per_seed: Iterable[tuple[TasteArtist, list[dict[str, Any]]]],
    *,
    owned_names: set[str],
    dismissed_names: set[str] = frozenset(),  # type: ignore[assignment]
) -> list[ArtistCandidate]:
    """Merge similar-artist lists from several seeds.

    Duplicates (same MusicBrainz id or same normalized name) collapse into one candidate whose score is
    the sum of seed_weight * similarity over the seeds that suggested it; the reason names the seed that
    contributed most. Artists the user already owns, and dismissed artists, are dropped.
    """
    merged: dict[str, ArtistCandidate] = {}
    by_name: dict[str, str] = {}
    for seed, similar in per_seed:
        for row in similar:
            name = str(row.get("name") or "")
            key = normalize(name)
            mbid = row.get("mbid") or ""
            if not key or key in owned_names or key in dismissed_names:
                continue
            k = mbid or by_name.get(key) or key
            if key in by_name:
                k = by_name[key]
            by_name[key] = k
            gain = seed.weight * float(row.get("score") or 0.0)
            cand = merged.get(k)
            if cand is None:
                cand = merged[k] = ArtistCandidate(mbid=mbid, name=name, score=0.0, reason_artist=seed.name)
            cand.mbid = cand.mbid or mbid
            cand.score += gain
            cand.contributions[seed.name] = cand.contributions.get(seed.name, 0.0) + gain
    for cand in merged.values():
        cand.reason_artist = max(cand.contributions, key=lambda s: cand.contributions[s])
    return sorted(merged.values(), key=lambda c: (-c.score, c.name.lower()))


def reason_for(seed_name: str) -> str:
    return f"Because you have {seed_name}"


# ------------------------------------------------------------------ cache reads (no network)

def dismissed_keys(db: Session) -> tuple[set[tuple[str, str]], set[str]]:
    rows = db.execute(select(RecDismissal.kind, RecDismissal.spotify_id, RecDismissal.name)).all()
    return {(k, s) for k, s, _ in rows}, {normalize(n) for k, _, n in rows if k == "artist" and n}


def visible_recommendations(
    db: Session, *, kind: str = "all", q: str | None = None, limit: int = 60, offset: int = 0,
    owned: Owned | None = None,
) -> tuple[list[RecCandidate], int]:
    """Cached recommendations minus dismissed and already-owned ones. Pure DB: never calls out."""
    owned = owned or owned_sets(db)
    dismissed, _ = dismissed_keys(db)
    dismissed_artists = {s for k, s in dismissed if k == "artist"}
    stmt = select(RecCandidate).order_by(RecCandidate.score.desc(), RecCandidate.id)
    if kind in ("artist", "album"):
        stmt = stmt.where(RecCandidate.kind == kind)
    needle = normalize(q) if q else ""
    out: list[RecCandidate] = []
    for rec in db.scalars(stmt):
        if (rec.kind, rec.spotify_id) in dismissed:
            continue
        if rec.kind == "artist":
            if rec.spotify_id in owned.artist_ids or normalize(rec.name) in owned.artist_names:
                continue
        else:
            if rec.spotify_artist_id and rec.spotify_artist_id in dismissed_artists:
                continue
            if rec.spotify_id in owned.album_ids:
                continue
            if (normalize(rec.subtitle or ""), edition_key(rec.name)) in owned.album_keys:
                continue
        if needle and needle not in normalize(f"{rec.name} {rec.subtitle or ''}"):
            continue
        out.append(rec)
    return out[offset: offset + limit], len(out)


def rec_dict(r: RecCandidate) -> dict[str, Any]:
    return {
        "id": r.id, "kind": r.kind, "spotify_id": r.spotify_id, "name": r.name, "subtitle": r.subtitle,
        "image_url": r.image_url, "reason": r.reason, "source": r.source,
        "spotify_artist_id": r.spotify_artist_id if r.kind == "album" else r.spotify_id,
    }


def dismiss(db: Session, rec_id: int) -> bool:
    rec = db.get(RecCandidate, rec_id)
    if rec is None:
        return False
    if db.scalar(select(RecDismissal.id).where(RecDismissal.kind == rec.kind, RecDismissal.spotify_id == rec.spotify_id)) is None:
        db.add(RecDismissal(kind=rec.kind, spotify_id=rec.spotify_id, name=rec.name))
    db.flush()
    return True


def reset_dismissals(db: Session) -> int:
    res = db.execute(delete(RecDismissal))
    return res.rowcount or 0  # type: ignore[attr-defined]


def dismissal_count(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(RecDismissal)) or 0


def status(db: Session, *, enabled: bool, running: bool) -> dict[str, Any]:
    """Progress/readiness for the dashboard and Discover page (DB only)."""
    prog = meta.get_json(db, PROGRESS_KEY) or {}
    cached = db.scalar(select(func.count()).select_from(RecCandidate)) or 0
    last = meta.get_meta(db, LAST_RUN_KEY)
    building = bool(enabled and cached == 0 and (running or last is None))
    progress = None
    if running or building:
        total = int(prog.get("total") or 0)
        progress = {"done": int(prog.get("done") or 0), "total": total}
    return {"enabled": enabled, "building": building, "progress": progress, "last_run": last, "cached": cached}


# ------------------------------------------------------------------ the daily task

def _set_progress(done: int, total: int, phase: str) -> None:
    with session_scope() as db:
        meta.set_json(db, PROGRESS_KEY, {"done": done, "total": total, "phase": phase})


async def _mbid_for(db_name: str, mb: MusicBrainzApi) -> str | None:
    key = normalize(db_name)[:255]
    with session_scope() as db:
        row = db.get(MbArtistCache, key)
        if row is not None and row.checked_at > utcnow() - MB_CACHE_TTL:
            return row.mbid
    mbid: str | None = None
    for hit in await mb.search_artist(db_name):
        if hit["score"] >= 90 and normalize(hit["name"]) == key:
            mbid = hit["mbid"]
            break
    with session_scope() as db:
        row = db.get(MbArtistCache, key)
        if row is None:
            db.add(MbArtistCache(name_key=key, mbid=mbid))
        else:
            row.mbid, row.checked_at = mbid, utcnow()
    return mbid


def _match_artist(name: str, results: list[dict[str, Any]]) -> dict[str, Any] | None:
    key = normalize(name)
    return next((a for a in results if a.get("id") and normalize(a.get("name") or "") == key), None)


def _match_album(title: str, artist: str, results: list[dict[str, Any]]) -> dict[str, Any] | None:
    tkey, akey = edition_key(title), normalize(artist)
    for a in results:
        if not a.get("id") or edition_key(a.get("name") or "") != tkey:
            continue
        if any(normalize(x.get("name") or "") == akey for x in a.get("artists") or []):
            return a
    return None


# ------------------------------------------------------------------ variety helpers (pure logic)

def pick_seeds(profile: list[TasteArtist], *, max_seeds: int, top: int, rng: random.Random | None = None) -> list[TasteArtist]:
    """Seeds for a run: the few heaviest artists plus a weighted random sample of the rest.

    Sampling uses sqrt(tracks) so a library dominated by one or two artists still spreads its
    seeds across everything else, and different runs explore different parts of the library.
    Seed weights are re-normalised on log(1 + tracks), so one huge artist cannot drown out
    the similarity scores coming from the others.
    """
    rng = rng or random.Random()
    chosen = list(profile[:top])
    rest = list(profile[top:])
    while rest and len(chosen) < max_seeds:
        weights = [math.sqrt(max(a.tracks, 0.01)) for a in rest]
        idx = rng.choices(range(len(rest)), weights=weights, k=1)[0]
        chosen.append(rest.pop(idx))
    total = sum(math.log1p(a.tracks) for a in chosen) or 1.0
    return [TasteArtist(a.name, a.spotify_artist_id, a.tracks, math.log1p(a.tracks) / total) for a in chosen]


def cap_per_seed(cands: list[ArtistCandidate], *, cap: int, limit: int) -> list[ArtistCandidate]:
    """Strongest candidates first, but no more than ``cap`` credited to the same seed artist."""
    used: Counter[str] = Counter()
    out: list[ArtistCandidate] = []
    for c in cands:
        if used[c.reason_artist] >= cap:
            continue
        used[c.reason_artist] += 1
        out.append(c)
        if len(out) >= limit:
            break
    return out


def diversify(recs: list[dict[str, Any]], *, albums_per_artist: int = 2) -> list[dict[str, Any]]:
    """Order resolved suggestions for display: mostly albums, spread across seed artists.

    Slots follow an album, album, artist pattern; each slot takes the strongest remaining
    suggestion whose seed ("Because you have X") has been used the least so far, and avoids
    putting two albums by the same artist next to each other where possible.
    """
    pools: dict[str, list[dict[str, Any]]] = {
        k: sorted((r for r in recs if r["kind"] == k), key=lambda r: -r["score"]) for k in ("album", "artist")
    }
    pattern = ["album"] * albums_per_artist + ["artist"]
    used_seed: Counter[str] = Counter()
    used_artist: Counter[str] = Counter()
    out: list[dict[str, Any]] = []
    i = 0
    while pools["album"] or pools["artist"]:
        kind = pattern[i % len(pattern)]
        i += 1
        pool = pools[kind] or pools["artist" if kind == "album" else "album"]

        def key(j: int, pool: list[dict[str, Any]] = pool) -> tuple[int, int, float]:
            r = pool[j]
            return used_seed[r["reason_artist"]], used_artist[normalize(r.get("subtitle") or r["name"])], -r["score"]

        r = pool.pop(min(range(len(pool)), key=key))
        used_seed[r["reason_artist"]] += 1
        used_artist[normalize(r.get("subtitle") or r["name"])] += 1
        out.append(r)
    return out


async def run_discover(
    ctx: AppContext, tlog: TaskLog, lb: ListenBrainzApi, mb: MusicBrainzApi, *,
    max_seeds: int = 30, top_seeds: int = 6, max_artists: int = 20, album_artists: int = 36,
    per_seed_cap: int = 3, albums_each: int = 2, batch_size: int = 4, batch_pause: float = 1.0,
    rng: random.Random | None = None,
) -> str | None:
    if ctx.upgrade_error is not None:
        tlog.info("the v2 database upgrade did not complete; Discover is unavailable")
        return "skipped"
    if not ctx.settings.current.discover_enabled:
        tlog.info("Discover is turned off")
        return "skipped"
    if not ctx.health.is_up("spotify"):
        tlog.info("Spotify is not reachable right now; trying again next run")
        return "skipped"
    with session_scope() as db:
        profile = taste_profile(db)
        dismissed, dismissed_names = dismissed_keys(db)
        owned = owned_sets(db)
    if not profile:
        _set_progress(0, 0, "idle")
        with session_scope() as db:
            meta.set_meta(db, LAST_RUN_KEY, utcnow().isoformat() + "Z")
        return "nothing to base suggestions on yet: the library is empty"

    run_id = uuid.uuid4().hex[:12]
    seeds = pick_seeds(profile, max_seeds=max_seeds, top=top_seeds, rng=rng)
    _set_progress(0, len(seeds), "finding similar artists")
    tlog.info("taste profile: %d artists; using %d as seeds", len(profile), len(seeds))

    # 1) similar artists per seed (MusicBrainz id lookup <= 1 req/s, ListenBrainz throttled)
    per_seed: list[tuple[TasteArtist, list[dict[str, Any]]]] = []
    lb_failures = 0
    for n, seed in enumerate(seeds, 1):
        try:
            mbid = await _mbid_for(seed.name, mb)
            if not mbid:
                tlog.info("no MusicBrainz match for %s; skipping", seed.name)
                continue
            per_seed.append((seed, await lb.similar_artists(mbid)))
        except ServiceUnavailable as exc:
            lb_failures += 1
            tlog.warning("%s", exc.message)
            if lb_failures >= 3:
                return "an external service is unavailable; keeping the existing suggestions"
        except ServiceError as exc:
            tlog.warning("%s: %s", seed.name, exc.message)
        _set_progress(n, len(seeds), "finding similar artists")
    all_cands = aggregate_artist_candidates(per_seed, owned_names=owned.artist_names, dismissed_names=dismissed_names)
    if not all_cands:
        with session_scope() as db:
            meta.set_meta(db, LAST_RUN_KEY, utcnow().isoformat() + "Z")
        _set_progress(0, 0, "idle")
        return "no new candidates found"
    artist_cands = cap_per_seed(all_cands, cap=per_seed_cap, limit=max_artists)
    album_source = cap_per_seed(all_cands, cap=per_seed_cap + 1, limit=album_artists)

    total = len(artist_cands) + len(album_source)
    done = 0
    _set_progress(done, total, "matching on Spotify")
    tlog.info("%d artist and %d album-artist candidates to match on Spotify", len(artist_cands), len(album_source))
    resolved: list[dict[str, Any]] = []
    seen_albums: set[str] = set()
    sp = ctx.spotify

    async def resolve_artist(c: ArtistCandidate) -> None:
        res = await sp.search(c.name, "artist", 5, background=True)
        hit = _match_artist(c.name, res["artists"])
        if hit is None or ("artist", hit["id"]) in dismissed or hit["id"] in owned.artist_ids:
            return
        resolved.append({"kind": "artist", "spotify_id": hit["id"], "name": hit["name"], "subtitle": None,
                         "image_url": hit.get("image"), "spotify_artist_id": hit["id"], "score": c.score,
                         "reason_artist": c.reason_artist, "source": "listenbrainz"})

    async def find_album(title: str, artist: str) -> dict[str, Any] | None:
        res = await sp.search(f'album:"{title}" artist:"{artist}"', "album", 5, background=True)
        hit = _match_album(title, artist, res["albums"])
        if hit is None:  # strict field search misses some titles (punctuation, accents)
            res = await sp.search(f"{title} {artist}", "album", 5, background=True)
            hit = _match_album(title, artist, res["albums"])
        return hit

    async def resolve_albums(c: ArtistCandidate) -> None:
        if not c.mbid:
            return
        groups = await lb.top_release_groups(c.mbid, limit=6)
        source = "listenbrainz"
        if not groups:
            groups = await mb.release_groups(c.mbid, limit=4)
            source = "musicbrainz"
        found = 0
        tried: set[str] = set()
        for rank, g in enumerate(groups):
            title = g.get("title") or ""
            if not title or edition_key(title) in tried or found >= albums_each:
                continue
            tried.add(edition_key(title))
            hit = await find_album(title, c.name)
            if hit is None or ("album", hit["id"]) in dismissed or hit["id"] in owned.album_ids:
                continue
            if (hit.get("album_type") or "album") not in ("album", "compilation") and rank > 0:
                continue  # skip singles unless it is the artist's top release
            a0 = (hit.get("artists") or [{}])[0]
            ek = f"{normalize(a0.get('name') or c.name)}|{edition_key(hit['name'])}"
            if ek in seen_albums or (normalize(a0.get("name") or ""), edition_key(hit["name"])) in owned.album_keys:
                continue
            seen_albums.add(ek)
            found += 1
            resolved.append({"kind": "album", "spotify_id": hit["id"], "name": hit["name"], "subtitle": a0.get("name"),
                             "image_url": hit.get("image"), "spotify_artist_id": a0.get("id"),
                             "score": c.score * (1.0 - 0.1 * rank), "reason_artist": c.reason_artist, "source": source})

    jobs: list[tuple[Any, Any]] = [(resolve_albums, c) for c in album_source] + [(resolve_artist, c) for c in artist_cands]
    stopped = False
    for i in range(0, len(jobs), batch_size):
        for fn, arg in jobs[i: i + batch_size]:
            try:
                await fn(arg)
            except ServiceUnavailable as exc:
                tlog.warning("%s is unavailable (%s); stopping early, keeping what was matched", exc.service, exc.message)
                stopped = True
                break
            except ServiceError as exc:
                tlog.warning("could not match a candidate: %s", exc.message)
            done += 1
        _set_progress(done, total, "matching on Spotify")
        if stopped:
            break
        await asyncio.sleep(batch_pause)

    # 3) write the cache in display order (unresolvable candidates were never added).
    #    ``score`` becomes the rank so the page shows the diversified album/artist mix.
    ordered = diversify(resolved, albums_per_artist=2)
    with session_scope() as db:
        for pos, r in enumerate(ordered):
            row = db.scalar(select(RecCandidate).where(RecCandidate.kind == r["kind"],
                                                       RecCandidate.spotify_id == r["spotify_id"]))
            fields = dict(name=r["name"], subtitle=r["subtitle"], image_url=r["image_url"],
                          spotify_artist_id=r["spotify_artist_id"], reason=reason_for(r["reason_artist"]),
                          reason_artist=r["reason_artist"], source=r["source"], score=float(len(ordered) - pos),
                          run_id=run_id)
            if row is None:
                db.add(RecCandidate(kind=r["kind"], spotify_id=r["spotify_id"], **fields))
            else:
                for k, v in fields.items():
                    setattr(row, k, v)
        if resolved and not stopped:
            db.execute(delete(RecCandidate).where((RecCandidate.run_id != run_id) | RecCandidate.run_id.is_(None)))
        meta.set_meta(db, LAST_RUN_KEY, utcnow().isoformat() + "Z")
    _set_progress(done, total, "idle")
    albums = sum(1 for r in resolved if r["kind"] == "album")
    seeds_used = len({r["reason_artist"] for r in resolved})
    return (f"cached {len(resolved)} suggestions ({albums} albums, {len(resolved) - albums} artists, "
            f"from {seeds_used} of your artists)")
