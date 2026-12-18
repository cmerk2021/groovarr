"""In-process fakes for slskd, Spotify, Navidrome and lrclib.

Enabled with ``GROOVARR_MOCK_SERVICES=true``. They make the whole app usable
without live services: a small fake catalog, searches that return plausible
Soulseek results (including near-misses, lossy-only and missing tracks), and
downloads that write real (sine-wave) audio files so the processing pipeline
runs end to end.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import shutil
import time
import uuid
from pathlib import Path
from typing import Any

from app.services.errors import NotFound, ServiceUnavailable
from app.services.lrclib import Lyrics
from app.utils.normalize import normalize

# ---------------------------------------------------------------------------
# Fake catalog
# ---------------------------------------------------------------------------


def _sid(seed: str) -> str:
    alphabet = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
    h = int(hashlib.sha256(seed.encode()).hexdigest(), 16)
    out = []
    for _ in range(22):
        h, r = divmod(h, 62)
        out.append(alphabet[r])
    return "".join(out)


def _img(seed: str) -> list[dict[str, Any]]:
    return [{"url": f"https://picsum.photos/seed/{seed}/640/640", "width": 640, "height": 640}]


_ARTISTS = [
    {"name": "The Midnight Owls", "genres": ["indie rock", "dream pop"]},
    {"name": "Lena Vos", "genres": ["electropop"]},
    {"name": "Copper Canyon", "genres": ["americana", "folk"]},
]
_ALBUMS = [
    # artist index, name, type, date, tracks (title, seconds, features)
    (0, "Night Flight", "album", "2021-04-16", [
        ("Wings at Dusk", 31, []), ("Silver Lining", 34, []), ("Owl Song", 28, ["Lena Vos"]),
        ("Hollow Moon", 33, []), ("Rare Bird", 30, []), ("Morning Light", 36, []),
    ]),
    (0, "Night Flight (Deluxe Edition)", "album", "2022-01-14", [
        ("Wings at Dusk", 31, []), ("Silver Lining", 34, []), ("Owl Song", 28, ["Lena Vos"]),
        ("Hollow Moon", 33, []), ("Rare Bird", 30, []), ("Morning Light", 36, []), ("Night Flight (Demo)", 29, []),
    ]),
    (0, "Feathers EP", "single", "2019-09-01", [
        ("Feathers", 27, []), ("Quiet Streets", 30, []), ("Lanterns", 32, []), ("Feathers - Live", 35, []),
    ]),
    (1, "Neon Hearts", "album", "2023-06-02", [
        ("Neon Hearts", 30, []), ("Static Love", 29, []), ("Satellites", 33, ["The Midnight Owls"]),
        ("Afterglow", 31, []), ("City of Glass", 34, []),
    ]),
    (1, "Static Love", "single", "2023-03-10", [("Static Love", 29, [])]),
    (2, "Dust & Gold", "album", "2020-08-21", [
        ("Dust & Gold", 32, []), ("River Road", 30, []), ("Campfire Hymn", 35, []), ("Coyote Moon", 31, []),
        ("Long Way Home", 33, []), ("Desert Rain", 29, []), ("Open Range", 30, []), ("Sundown", 34, []),
    ]),
]
_PLAYLISTS = [("Groovarr Demo Mix", [(0, 1), (0, 2), (3, 0), (3, 2), (5, 1), (5, 3), (0, 4), (2, 0)])]


class _Catalog:
    def __init__(self) -> None:
        self.artists: dict[str, dict[str, Any]] = {}
        self.albums: dict[str, dict[str, Any]] = {}
        self.tracks: dict[str, dict[str, Any]] = {}
        self.playlists: dict[str, dict[str, Any]] = {}
        artist_objs = []
        for a in _ARTISTS:
            aid = _sid("artist:" + a["name"])
            obj = {"id": aid, "name": a["name"], "type": "artist", "genres": a["genres"],
                   "images": _img(aid), "followers": {"total": 12345}}
            self.artists[aid] = obj
            artist_objs.append(obj)
        album_list = []
        for ai, name, typ, date, tracks in _ALBUMS:
            artist = artist_objs[ai]
            alid = _sid(f"album:{artist['name']}:{name}")
            aref = {"id": artist["id"], "name": artist["name"]}
            album = {
                "id": alid, "name": name, "album_type": typ, "release_date": date, "total_tracks": len(tracks),
                "artists": [aref], "images": _img(alid), "label": "Mock Records", "genres": [],
                "external_ids": {"upc": alid[:12]},
            }
            simple_tracks = []
            for n, (title, secs, feats) in enumerate(tracks, start=1):
                tid = _sid(f"track:{alid}:{n}")
                arts = [aref] + [
                    {"id": _sid("artist:" + f), "name": f} for f in feats
                ]
                t = {"id": tid, "name": title, "artists": arts, "duration_ms": secs * 1000 + 250,
                     "track_number": n, "disc_number": 1, "explicit": False, "type": "track",
                     "external_ids": {"isrc": f"QZMCK{alid[:3].upper()}{n:04d}"}}
                simple_tracks.append(t)
                self.tracks[tid] = {**t, "album": {k: v for k, v in album.items() if k != "tracks"}}
            album["tracks"] = {"items": simple_tracks, "next": None}
            self.albums[alid] = album
            album_list.append((ai, album))
        self.artist_albums: dict[str, list[dict[str, Any]]] = {}
        for ai, album in album_list:
            aid = artist_objs[ai]["id"]
            group = album["album_type"]
            entry = {k: v for k, v in album.items() if k != "tracks"} | {"album_group": group}
            self.artist_albums.setdefault(aid, []).append(entry)
        # appears_on: Satellites features The Midnight Owls
        owls = artist_objs[0]["id"]
        neon = album_list[3][1]
        self.artist_albums[owls].append({k: v for k, v in neon.items() if k != "tracks"} | {"album_group": "appears_on"})
        for pname, refs in _PLAYLISTS:
            pid = _sid("playlist:" + pname)
            items = []
            for album_idx, track_idx in refs:
                alb = album_list[album_idx][1]
                tid = alb["tracks"]["items"][track_idx]["id"]
                items.append({"track": self.tracks[tid]})
            self.playlists[pid] = {"id": pid, "name": pname, "description": "Mock playlist",
                                   "owner": {"display_name": "groovarr"}, "images": _img(pid),
                                   "tracks": {"items": items, "next": None, "total": len(items)}}


CATALOG = _Catalog()


class MockSpotifyApi:
    async def aclose(self) -> None:
        return None

    async def check(self) -> dict[str, Any]:
        return {"ok": True, "mock": True}

    async def get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        await asyncio.sleep(0.01)
        params = params or {}
        parts = [p for p in path.replace("https://api.spotify.com/v1", "").split("?")[0].split("/") if p]
        c = CATALOG
        if parts[0] == "search":
            q = normalize(re.sub(r"\b(?:album|artist|track):", " ", str(params.get("q", ""))))  # field filters
            words = q.split()

            def hit(text: str) -> bool:
                n = normalize(text)
                return bool(words) and all(w in n for w in words) or (q and q in n)

            tracks = [t for t in c.tracks.values() if hit(f"{t['name']} {t['artists'][0]['name']} {t['album']['name']}")]
            albums = [{k: v for k, v in a.items() if k != "tracks"} for a in c.albums.values()
                      if hit(f"{a['name']} {a['artists'][0]['name']}")]
            artists = [a for a in c.artists.values() if hit(a["name"])]
            if not (tracks or albums or artists) and q:
                tracks = [t for t in c.tracks.values() if any(w in normalize(t["name"]) for w in words)]
            return {"artists": {"items": artists[:10]}, "albums": {"items": albums[:10]},
                    "tracks": {"items": tracks[:10]}}
        if parts[0] == "tracks" and len(parts) == 2:
            if parts[1] in c.tracks:
                return c.tracks[parts[1]]
        elif parts[0] == "albums" and len(parts) == 2:
            if parts[1] in c.albums:
                return c.albums[parts[1]]
        elif parts[0] == "artists" and len(parts) == 2:
            if parts[1] in c.artists:
                return c.artists[parts[1]]
        elif parts[0] == "artists" and len(parts) == 3 and parts[2] == "albums":
            return {"items": c.artist_albums.get(parts[1], []), "next": None}
        elif parts[0] == "playlists" and len(parts) == 2:
            if parts[1] in c.playlists:
                return c.playlists[parts[1]]
        elif parts[0] == "playlists" and len(parts) == 3:
            if parts[1] in c.playlists:
                return c.playlists[parts[1]]["tracks"]
        raise NotFound("spotify", "not found", 404)


# ---------------------------------------------------------------------------
# slskd
# ---------------------------------------------------------------------------


class MockSlskd:
    """Fake slskd. Toggle ``up`` to simulate the service going away."""

    def __init__(self, downloads_dir: Path) -> None:
        self.root = downloads_dir
        self.up = True
        self.transfers: dict[str, dict[str, Any]] = {}
        self.searches = 0
        # peers whose downloads slskd fails to enqueue with HTTP 500 (as real slskd does
        # when a peer refuses or can't be reached) while slskd itself stays healthy
        self.refusing_users: set[str] = set()

    def _require_up(self) -> None:
        if not self.up:
            raise ServiceUnavailable("slskd", "mock slskd is stopped")

    async def aclose(self) -> None:
        return None

    async def check(self) -> dict[str, Any]:
        self._require_up()
        return {"version": "mock", "state": "Connected, LoggedIn"}

    async def downloads_dir(self) -> str | None:
        return str(self.root)

    async def stats(self) -> dict[str, Any]:
        active = [t for t in self.transfers.values() if t.get("state") == "InProgress"]
        return {"transfer_speed_bps": 0, "active_transfers": len(active), "share_status": "ok"}

    async def rescan_shares(self) -> None:
        self._require_up()

    def _files_for_album(self, album: dict[str, Any], user: str, fmt: str) -> dict[str, Any]:
        artist = album["artists"][0]["name"]
        files = []
        for t in album["tracks"]["items"]:
            if "rare" in t["name"].lower():
                continue  # nobody shares this one -> Unavailable
            secs = t["duration_ms"] // 1000
            ext = "flac" if fmt == "flac" else "mp3"
            fn = f"@@music\\{artist}\\{album['name']}\\{t['track_number']:02d} - {t['name']}.{ext}"
            if fmt == "flac":
                files.append({"filename": fn, "size": secs * 110_000, "extension": "flac", "length": secs,
                              "sampleRate": 44100, "bitDepth": 16})
            else:
                files.append({"filename": fn, "size": secs * 40_000, "extension": "mp3", "length": secs,
                              "bitRate": 320})
        return {"username": user, "files": files, "hasFreeUploadSlot": True, "uploadSpeed": 2_500_000,
                "queueLength": 0}

    async def search(self, query: str, timeout_s: int) -> list[dict[str, Any]]:
        self._require_up()
        self.searches += 1
        await asyncio.sleep(1.0)
        self._require_up()
        words = set(normalize(query).split())
        responses: list[dict[str, Any]] = []
        for album in CATALOG.albums.values():
            if "deluxe" in album["name"].lower():
                continue
            artist = album["artists"][0]["name"]
            hay = set(normalize(f"{artist} {album['name']}").split())
            track_words = [set(normalize(t["name"]).split()) for t in album["tracks"]["items"]]
            if not (words <= hay or any(words <= (tw | hay) for tw in track_words)):
                continue
            if artist == "Copper Canyon":
                # only a mislabeled, low-confidence match is shared -> Awaiting approval
                resp = self._files_for_album(album, "folkfan", "mp3")
                for f in resp["files"]:
                    f["filename"] = f["filename"].replace("@@music\\Copper Canyon\\", "@@music\\Various\\")
                    f["length"] = (f["length"] or 0) + 4
                responses.append(resp)
                continue
            responses.append(self._files_for_album(album, "mockuser_flac", "flac"))
            responses.append(self._files_for_album(album, "mockuser_mp3", "mp3"))
        return responses

    async def enqueue_download(self, username: str, filename: str, size: int) -> None:
        self._require_up()
        if username in self.refusing_users:
            raise ServiceUnavailable("slskd", f"HTTP 500: failed to enqueue download from {username}", 500)
        tid = str(uuid.uuid4())
        self.transfers[tid] = {"id": tid, "username": username, "filename": filename, "size": size,
                               "started": time.monotonic(), "state": "Queued, Remotely", "written": False}

    async def get_user_downloads(self, username: str) -> list[dict[str, Any]]:
        self._require_up()
        out = []
        for t in self.transfers.values():
            if t["username"] != username:
                continue
            elapsed = time.monotonic() - t["started"]
            if t["state"].startswith("Completed"):
                pass
            elif elapsed < 1:
                t["state"] = "Queued, Remotely"
            elif elapsed < 4:
                t["state"] = "InProgress"
            else:
                await self._write_file(t)
                t["state"] = "Completed, Succeeded"
            pct = 100.0 if t["state"].startswith("Completed") else max(0.0, min(99.0, (elapsed - 1) / 3 * 100))
            out.append({"id": t["id"], "username": username, "filename": t["filename"], "state": t["state"],
                        "percentComplete": pct, "size": t["size"], "bytesTransferred": int(t["size"] * pct / 100)})
        return out

    async def cancel_download(self, username: str, transfer_id: str, remove: bool = True) -> None:
        self._require_up()
        if remove:
            self.transfers.pop(transfer_id, None)
        elif transfer_id in self.transfers:
            self.transfers[transfer_id]["state"] = "Completed, Cancelled"

    async def _write_file(self, t: dict[str, Any]) -> None:
        if t["written"]:
            return
        parts = [p for p in t["filename"].replace("/", "\\").split("\\") if p]
        dest = self.root / parts[-2] / parts[-1] if len(parts) > 1 else self.root / parts[-1]
        dest.parent.mkdir(parents=True, exist_ok=True)
        secs = 30
        for alb in CATALOG.albums.values():
            for tr in alb["tracks"]["items"]:
                if parts[-1].split(" - ", 1)[-1].rsplit(".", 1)[0] == tr["name"]:
                    secs = tr["duration_ms"] // 1000
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg:
            freq = 220 + (int(hashlib.md5(parts[-1].encode()).hexdigest(), 16) % 440)  # noqa: S324
            codec = ["-c:a", "flac"] if dest.suffix == ".flac" else ["-c:a", "libmp3lame", "-b:a", "320k"]
            proc = await asyncio.create_subprocess_exec(
                ffmpeg, "-nostdin", "-y", "-v", "error",
                "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={secs}:sample_rate=44100",
                "-f", "lavfi", "-i", f"anoisesrc=duration={secs}:color=white:amplitude=0.02:sample_rate=44100",
                "-filter_complex", "amix=inputs=2:normalize=0,aformat=channel_layouts=stereo",
                *codec, str(dest),
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
            )
            await proc.wait()
        else:
            dest.write_bytes(b"\0" * 1024)
        t["written"] = True


class MockNavidrome:
    def __init__(self) -> None:
        self.scans = 0

    async def aclose(self) -> None:
        return None

    async def check(self) -> dict[str, Any]:
        return {"version": "mock", "type": "navidrome"}

    async def start_scan(self) -> None:
        self.scans += 1

    async def scan_status(self) -> dict[str, Any]:
        return {"scanning": False, "count": 0}

    async def stats(self) -> dict[str, Any]:
        return {"total_songs": 0, "last_scan": None, "scanning": False}


class MockMusicBrainz:
    """Deterministic MusicBrainz: ids are derived from names; every catalog artist 'exists'."""

    async def aclose(self) -> None:
        return None

    async def search_artist(self, name: str) -> list[dict[str, Any]]:
        return [{"mbid": f"mbid-{normalize(name).replace(' ', '-')}", "name": name, "score": 100}]

    async def release_groups(self, mbid: str, limit: int = 5) -> list[dict[str, Any]]:
        return []


class MockListenBrainz:
    """Every artist in the fake catalog is 'similar' to every other one."""

    async def aclose(self) -> None:
        return None

    async def similar_artists(self, mbid: str, limit: int = 20) -> list[dict[str, Any]]:
        out = []
        for i, a in enumerate(CATALOG.artists.values()):
            other = f"mbid-{normalize(a['name']).replace(' ', '-')}"
            if other != mbid:
                out.append({"mbid": other, "name": a["name"], "score": 0.9 - i * 0.1})
        return out

    async def top_release_groups(self, mbid: str, limit: int = 3) -> list[dict[str, Any]]:
        for a in CATALOG.artists.values():
            if mbid == f"mbid-{normalize(a['name']).replace(' ', '-')}":
                return [{"mbid": "x", "title": al["name"], "listens": 1}
                        for al in CATALOG.albums.values() if al["artists"][0]["id"] == a["id"]][:limit]
        return []


class MockLrclib:
    """Titles whose length is a multiple of 4 get word-synced lyrics; of 3, plain only; else line-synced."""

    async def aclose(self) -> None:
        return None

    async def lookup(
        self, artist: str, title: str, album: str, duration_s: int, isrc: str | None = None
    ) -> Lyrics | None:
        await asyncio.sleep(0.01)
        if "instrumental" in title.lower():
            return Lyrics(None, None, True)
        if len(title) % 4 == 0:
            return Lyrics(
                f"[00:01.00] {title}\n[00:05.00] by {artist}",
                f"{title}\nby {artist}",
                enhanced=f"[00:01.00]<00:01.00>{title} <00:03.00>\n[00:05.00]<00:05.00>by <00:06.00>{artist} <00:08.00>",
                source="mock",
            )
        if len(title) % 3 == 0:
            return Lyrics(None, f"{title}\nplain lyrics line one\nplain lyrics line two")
        return Lyrics(
            f"[00:01.00] {title}\n[00:05.00] by {artist}\n[00:10.00] (mock synced lyrics)",
            f"{title}\nby {artist}\n(mock synced lyrics)",
        )