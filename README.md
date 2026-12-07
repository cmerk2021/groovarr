# Groovarr

**Search Spotify, download from Soulseek, and get a clean, tagged library in Navidrome.**

Groovarr is a self-hosted, *arr-style web app for people who run [slskd](https://github.com/slskd/slskd) and
[Navidrome](https://www.navidrome.org/) on a home server. You search Spotify (or paste a Spotify link).
Groovarr then:

1. finds matching files on Soulseek through slskd and scores them (lossless preferred),
2. downloads the best match,
3. checks the download (decodes cleanly, right length, not fake lossless),
4. files it as `/music/{Album Artist}/{Album}/{NN} {Title}.ext`,
5. converts it to your library format,
6. tags it using Spotify metadata only, with embedded cover art and a `cover.jpg`,
7. adds lyrics from [lrclib](https://lrclib.net) (synced when available),
8. applies ReplayGain with `rsgain`,
9. starts a Navidrome scan.

Day to day you only use the Groovarr web UI and Navidrome. You never need slskd's UI or the command line.

> Screenshots: _coming soon_ (`docs/screenshots/`): Home search, Artist discography, Queue, Approvals, Settings.

---

## Contents

- [Features](#features)
- [Quickstart with setup.sh](#quickstart-with-setupsh)
- [Manual Docker Compose](#manual-docker-compose)
- [Mounts, PUID/PGID and path mapping](#mounts-puidpgid-and-path-mapping)
- [Environment variables](#environment-variables)
- [Spotify limitations](#spotify-limitations)
- [Please share on Soulseek](#please-share-on-soulseek)
- [How it works](#how-it-works)
- [Uninstall](#uninstall)
- [Development](#development)
- [Design decisions](#design-decisions)
- [License](#license)

## Features

- **Search-first home page.** Type text or paste any Spotify track, album, artist, or playlist link or URI.
- **Track-level queue.** Albums, playlists, and artists expand into individual tracks, grouped under a request
  (for example, "Album X: 9/12 done"). Every state change is recorded in a per-item timeline.
- **Smart matching.** Each file gets a 0–100 score based on title, artist, album, track number, duration, format,
  bitrate, and the uploader's speed and queue. Files labelled live, karaoke, instrumental, remix, cover, demo, or
  acapella lose points unless the Spotify title includes that word.
- **Album-folder preference.** When several requested tracks come from the same album, Groovarr first looks for one
  Soulseek folder that has all of them. If it can't find a good one, it searches for each track separately.
- **Approvals.** Close-but-uncertain matches wait for you to choose, with the score breakdown shown.
  Tracks with no usable match become **Unavailable** and can be **Watched**: Groovarr retries them about once an hour.
- **Already-in-library detection.** Groovarr checks by Spotify ID first, then by the file path it would have created.
  Tracks you already have are never downloaded again.
- **Playlists.** You can send a request to a playlist folder, create or add to an `.m3u8` file (relative paths), and
  optionally hard-link tracks you already own into the folder.
- **Artist pages** show the full discography with duplicate editions collapsed. Albums and EPs are selected by
  default. You can monitor an artist so new releases are queued automatically.
- **Resilient.** Groovarr tracks the health of slskd, Navidrome, and Spotify. If one goes down, work that depends on it
  pauses (nothing is marked Failed) and resumes automatically. New downloads also pause when free disk space runs low.
  After a restart, in-progress downloads are matched up with slskd again.
- **File browser.** Expand artist, album, disc, and playlist folders under `/music`. View `.lrc` lyrics, cover images,
  and audio metadata (stream info, tags, embedded art). Delete files or whole folders, which also removes the tracks
  from Groovarr's library (so they don't show as Missing) and prunes `.m3u8` entries. A side panel shows disk usage
  per artist and album, plus how full the whole disk is.
- **Scheduled tasks** with editable intervals, an on/off toggle, a Run now button, and logs: watch retries,
  library reconcile, lyrics re-check, monitored artists, scans, stale cleanup, and database backups.
- **Logs page and diagnostics bundle.** A redacted diagnostics bundle (no secrets) is one click away.
- **Live updates** through a single Server-Sent Events stream.

## Quickstart with setup.sh

Requirements: Docker with the Compose plugin, a running slskd and Navidrome, and a free Spotify developer app
(see [Spotify limitations](#spotify-limitations)).

```bash
git clone https://github.com/<you>/groovarr.git
cd groovarr
./setup.sh
```

The script:

- checks Docker and Compose,
- finds your slskd and Navidrome containers and offers to:
  - use their music and downloads folders,
  - join their Docker network,
  - run as the same UID/GID,
- asks for any missing values (press Enter to keep a default),
- tests the slskd, Navidrome, and Spotify credentials,
- writes `.env` (mode 600) and `docker-compose.yml`, builds the image, and runs `docker compose up -d`.

Then open `http://<server>:8484`. The **setup wizard** walks you through three steps:

1. Create the admin account.
2. Connect Navidrome, slskd, and Spotify, with a live **Test** button for each.
3. Choose your library format, ReplayGain target, folder layout, and lyrics mode.

You can re-run the wizard any time from **Settings**.

`./setup.sh` is safe to run again. If a `.env` already exists, you can keep it, edit individual values, or start over.
For automation, use `./setup.sh --non-interactive`, which reads every value from environment variables
(`MUSIC_PATH` and `DOWNLOADS_PATH` are required). Run `./setup.sh --help` for the full list.

**Try it without any services:** set `GROOVARR_MOCK_SERVICES=true` to use the built-in fake slskd, Spotify, and
Navidrome, with a small demo catalog. Downloads are generated audio files, so the whole pipeline really runs.

## Manual Docker Compose

```bash
cp .env.example .env    # set MUSIC_PATH, DOWNLOADS_PATH, PUID/PGID, ...
chmod 600 .env
docker compose up -d --build
```

The included `docker-compose.yml` builds the image from this repository. To use a published image instead,
set `GROOVARR_IMAGE=ghcr.io/<owner>/groovarr:latest` and remove the `build:` line. The image is built for
amd64 and arm64 by `.github/workflows/docker.yml`.

If slskd and Navidrome run in Docker, Groovarr must share a network with them so it can reach them as
`http://slskd:5030` and `http://navidrome:4533`. Uncomment the `networks:` block in the compose file, or let
`setup.sh` add it for you.

## Mounts, PUID/PGID and path mapping

| Container path     | What it is | Required |
|--------------------|------------|----------|
| `/config`          | Groovarr's database, Spotify cache, encryption key, temp files, and backups. | yes |
| `/music`           | Your library: the **same folder Navidrome scans**. | yes |
| `/downloads`       | **slskd's downloads folder** (the same host folder slskd writes to). | yes |
| `/music-originals` | Optional archive of lossless originals. Turn it on in Settings → Library. | no |

**PUID/PGID.** The container starts as root only long enough to switch to `PUID:PGID`, the same way linuxserver.io
images do. It only changes ownership of `/config` and never of your library. Choose IDs that can read slskd's
downloads and write to your music folder; usually these are the same IDs slskd and Navidrome run as.
`setup.sh` can detect and copy them for you. `UMASK` (default `002`) controls the permissions of new files.

**Path mapping.** slskd may store downloads under a different path inside its own container, such as
`/app/downloads`. That's fine as long as it is the same host folder you mount into Groovarr at `/downloads`.
Groovarr normally finds completed files by name. Only fill in **slskd download path** in Settings
(`SLSKD_DOWNLOAD_PATH`) if slskd reports file locations and they differ from `/downloads`. When the two paths
are the same, this setting does nothing. The slskd **Test** button tells you which path slskd uses.

## Environment variables

Connection and library variables only **seed** the settings on the very first start. After that, the database is the
source of truth and you change everything in the web UI.

| Variable | Default | Purpose |
|---|---|---|
| `PUID` / `PGID` | `1000` | User and group the app runs as |
| `UMASK` | `002` | Permission mask for new files |
| `TZ` | `UTC` | Time zone |
| `GROOVARR_PORT` | `8484` | Host port for the web UI |
| `GROOVARR_IMAGE` | `groovarr:local` | Image to run (`groovarr:local` builds from source) |
| `CONFIG_PATH` | `./config` | Host folder mounted at `/config` |
| `MUSIC_PATH` | — | Host music library, mounted at `/music` |
| `DOWNLOADS_PATH` | — | Host slskd downloads folder, mounted at `/downloads` |
| `ORIGINALS_PATH` | — | Optional host folder mounted at `/music-originals` |
| `SLSKD_URL` | `http://slskd:5030` | slskd base URL |
| `SLSKD_API_KEY` | — | slskd API key (recommended) |
| `SLSKD_USERNAME` / `SLSKD_PASSWORD` | — | Used only when there is no API key |
| `SLSKD_DOWNLOAD_PATH` | — | slskd's own downloads path, if it differs from `/downloads` |
| `SLSKD_SHARE_SCAN` | `false` | Ask slskd to rescan its shares after imports |
| `NAVIDROME_URL` | `http://navidrome:4533` | Navidrome base URL (a sub-path is fine) |
| `NAVIDROME_USERNAME` / `NAVIDROME_PASSWORD` | — | Navidrome user, used for the Subsonic API |
| `SPOTIFY_CLIENT_ID` / `SPOTIFY_CLIENT_SECRET` | — | Your Spotify app credentials |
| `SPOTIFY_MARKET` | `US` | Country used for availability |
| `LIBRARY_FORMAT` | `keep` | `mp3_320`, `mp3_v0`, `aac_256`, `opus_160`, `flac`, `keep` |
| `REPLAYGAIN_TARGET` | `-14` | Target loudness in LUFS |
| `FOLDER_PATTERN` | `{albumartist}/{album}/{discfolder}/{track} {title}` | Library layout |
| `LYRICS_MODE` | `both` | `both`, `embed`, `sidecar`, `off` |
| `MIN_FREE_GB` | `5` | Pause new downloads below this much free space |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` |
| `GROOVARR_COOKIE_SECURE` | `auto` | `auto` sets the Secure cookie flag on HTTPS (proxy-aware) |
| `GROOVARR_MOCK_SERVICES` | `false` | Built-in fake services for demos and testing |

**Folder pattern tokens:** `{albumartist}`, `{artist}`, `{artists}`, `{album}`, `{title}`, `{track}` (two digits),
`{tracknumber}`, `{totaltracks}`, `{disc}`, `{discfolder}` (`Disc N`, only when an album has more than one disc),
`{year}`, and `{playlist}`. Each `/` in the pattern makes exactly one folder level, so a token value can never add
extra folders. Characters that aren't allowed in file names are cleaned up.

## Spotify limitations

Groovarr uses **your own** Spotify app with the client-credentials flow. There is no user login. As a result:

- **Public playlists, albums, artists, and tracks work.**
- **Private playlists and Liked Songs are not supported.** Make a playlist public, or copy its tracks into a
  public playlist of your own.
- Playlists made by Spotify itself (editorial and algorithmic ones, such as *Discover Weekly* or *Today's Top Hits*)
  are hidden from apps created after November 2024, and Spotify reports them as "not found". Groovarr explains this
  in the UI when it happens.

To create credentials, open <https://developer.spotify.com/dashboard> and create an app. Any redirect URI works,
because Groovarr never uses it. Copy the Client ID and Client Secret into the wizard. Spotify metadata is cached in
the database, and Groovarr waits as long as Spotify's `Retry-After` header asks.

## Please share on Soulseek

Soulseek works because people share. Many users won't upload to people who share nothing, so **sharing your music
folder in slskd's own settings** (`shares` → `directories`) makes downloads much more likely to succeed.
Groovarr never edits slskd's configuration or shares. It can only ask slskd to rescan, if you turn that on.

## How it works

**Item states:** `Pending → Searching → Matching → Downloading → Processing → Completed`, plus
`Awaiting approval`, `Failed`, `Unavailable`, `Watching`, and `Cancelled`. A single state-machine module
(`backend/app/core/state_machine.py`) allows or rejects every state change, and each change is written to the item's
timeline. Library tracks are separately marked `Missing` when the library reconcile task can't find their file.

**Scoring thresholds** (all configurable):

| Score | Result |
|---|---|
| 80 or higher | Downloaded automatically |
| 40 to 79 | Goes to **Approvals** |
| Below 40 | **Unavailable**, with an option to Watch |

Lossy files below 256 kbps (the default minimum) are never accepted. If a downloaded file fails validation, Groovarr
blacklists that source and tries the next candidate, up to three attempts.

**Rate limits** (Settings → Limits). The balanced default allows:

- 2 searches at a time, at least 2 s apart,
- about 200 searches per hour, with a small burst allowance,
- 4 downloads at a time.

A **Conservative** preset halves most of these. Search results are cached briefly. Watch retries only run when the
search budget has room to spare, and anything you start yourself always goes first.

**Processing** happens in a temp folder under `/config/tmp`. The finished file is copied into place on the library
disk under a temp name, then renamed, so Navidrome never sees a half-written file. Once processing succeeds, the
original is deleted from `/downloads`, or moved to `/music-originals` if archiving is on.

**Scans.** A Navidrome scan runs once 60 s pass with no new completions, or at most 10 minutes after the first
completion in a batch. It is retried if Navidrome is down. There is also a daily scheduled scan and manual buttons.

## Uninstall

```bash
./setup.sh uninstall          # lists what will be removed and asks you to type 'uninstall'
./setup.sh uninstall --yes    # no prompt
```

This removes:

- the Groovarr container, its Compose network, and its image,
- the Groovarr config folder (database, cache, key, logs, and backups),
- `.env` and `docker-compose.yml`.

It **never touches**:

- your music library, including every audio file, `.m3u8`, `.lrc`, and `cover.jpg`,
- slskd's downloads folder,
- `/music-originals`,
- slskd, Navidrome, or their configuration.

As a safety check, the config folder is only deleted if it looks like Groovarr's own (it contains `groovarr.db` or
`secret.key`) and contains none of your other folders.

## Development

```bash
# backend
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
pytest -q                                   # unit tests + end-to-end test against mock services (needs ffmpeg)
GROOVARR_CONFIG_DIR=/tmp/g/config GROOVARR_MUSIC_DIR=/tmp/g/music GROOVARR_DOWNLOADS_DIR=/tmp/g/dl \
GROOVARR_MOCK_SERVICES=true uvicorn app.main:app --port 8599 --reload

# frontend (proxies /api to :8599)
cd frontend && npm install && npm run dev
```

The OpenAPI docs are at `/api/docs`. Database schema changes go through Alembic (`backend/app/db/migrations`), and
migrations run automatically at startup.

Repository layout:

```
backend/app/   api/ (REST + SSE)  core/ (config, security, logging, events, state machine)
               db/ (models, migrations)  services/ (slskd, spotify, navidrome, lrclib, scoring, matching,
               transcode, tagging, library, m3u8, health, rate limiting, mocks)
               workers/ (queue engine, processor, scans)  tasks/ (scheduler + task definitions)  utils/
backend/tests/ frontend/ Dockerfile docker-compose.yml .env.example setup.sh docker/entrypoint.sh
```

## Design decisions

These are the places where the spec left room for interpretation, and the defaults Groovarr chose.

- **One process, one event loop.** Database access always happens on the asyncio loop with short synchronous
  SQLAlchemy sessions on SQLite (WAL). A session never stays open across an `await` after it has written, so the
  database can't block the loop. ffmpeg, rsgain, and the spectral check run as subprocesses, and mutagen tagging runs in
  a worker thread that never touches the database.
- **`Matching` means "candidate chosen, waiting for a download slot."** Auto-picked and user-approved candidates both
  wait in `Matching` until a slot opens. That's how the limit of 4 concurrent downloads is enforced. Approvals
  therefore go `Awaiting approval → Matching → Downloading`.
- **Titles that clearly don't match are rejected outright** (similarity below 0.5 with no phrase match). Otherwise the
  right artist, album, and quality could push the wrong song into Approvals.
- **Lossy sources are never upconverted.** With a FLAC target, a lossy download is kept in its original format and
  flagged in the UI. Lossy-to-lossy conversion is capped at the source bitrate, rounded down to a valid MP3 bitrate.
  MP3 V0 from a lossy source below 256 kbps uses CBR at the source bitrate.
- **Fake-lossless check.** For lossless files, Groovarr analyses a 30-second spectrum and looks for the sudden
  high-frequency cutoff that lossy encoders leave. It fails the file if that cutoff is below 19 kHz (configurable).
  Gentle, natural roll-off in old recordings does not count as a cutoff. File-size-based suspicion also costs points
  during scoring.
- **ReplayGain is per track** (rsgain `custom` mode, track gain tags). Album gain would require holding back a file
  until its whole album finished downloading, which doesn't suit a track-level queue.
- **Edition collapsing** prefers the standard edition: no deluxe or remaster words, not the clean version, and the
  earliest release. You can pick another edition from the dropdown. Spotify "singles" with 4 or more tracks count as
  EPs.
- **Monitored artists** queue new albums and EPs released after you start monitoring. New editions of a release you
  already know about are ignored.
- **Playlist folder file names** use `{artist} - {title}` (configurable via `playlist_pattern`). Playlist-folder
  requests don't get a `cover.jpg`, because the folder mixes albums.
- **`.m3u8` order** follows the Spotify order even when tracks finish out of order. Each new entry goes after its
  nearest earlier sibling that's already in the file.
- **Stalled downloads.** A transfer still queued at the remote user after 20 minutes (configurable) is cancelled,
  and Groovarr moves on to the next candidate.
- **Re-tagging adopted files** (files found by predicted path) is off by default, so Groovarr doesn't rewrite your
  existing files unless you ask.
- **Secrets.** Secrets are encrypted with Fernet using `/config/secret.key`, which is created on first run with mode
  600. The API never returns them; forms show "saved" instead. Logs pass through a redaction filter.
- **Sessions** use an HttpOnly `SameSite=Strict` cookie. Every state-changing API call also needs the
  `X-Groovarr-Request: 1` header, which a browser won't send cross-site without a CORS preflight. That blocks
  cross-site request forgery without breaking reverse proxies that rewrite `Host`. Failed logins are limited to
  5 per 5 minutes per IP.
- **The Docker image builds rsgain from source**, because upstream doesn't ship arm64 binaries. The image runs a
  single uvicorn worker, because the scheduler and workers live in that one process.
- **Spotify calls** use single-item catalog endpoints with search limits of 10 or fewer. These keep working under
  Spotify's development-mode restrictions.

## License

[MIT](LICENSE)
