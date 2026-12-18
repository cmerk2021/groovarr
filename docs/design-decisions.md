# Design decisions

Places where there was more than one reasonable way to do it, and what Groovarr does.

## Architecture

- **One process, one event loop.** Database work happens on the asyncio loop in short, synchronous SQLAlchemy
  sessions on SQLite (WAL mode). A session is never held open across an `await` after it has written, so the
  database can't block the loop. ffmpeg, rsgain, and the spectral check run as subprocesses. Tagging with mutagen
  runs in a worker thread that never touches the database.
- **A single uvicorn worker.** The scheduler and workers live in the same process, so running more than one would
  duplicate them.
- **`Matching` means "candidate chosen, waiting for a download slot."** Auto-picked and approved candidates both
  wait there until a slot opens. That's how the limit of 4 downloads at once is enforced, so an approved track goes
  `Awaiting approval → Matching → Downloading`.
- **The Docker image builds rsgain from source**, because upstream doesn't ship arm64 binaries.

## Matching and quality

- **Titles that clearly don't match are rejected.** That means similarity below 0.5 with no phrase match.
  Otherwise the right artist, album, and quality could push the wrong song into Approvals.
- **Lossy files are never upconverted.** With a FLAC target, a lossy download stays in its original format and is
  flagged in the UI. Lossy-to-lossy conversion never goes above the source bitrate, rounded down to a valid MP3
  bitrate. MP3 V0 from a lossy source under 256 kbps uses CBR at the source bitrate.
- **Fake-lossless check.** For lossless files, Groovarr analyzes 30 seconds of audio and looks for the sharp
  high-frequency cutoff that lossy encoders leave behind. A file fails if the cutoff is below 19 kHz (you can
  change this). The gentle roll-off in old recordings doesn't count. Suspicious file sizes also lose points when
  scoring.
- **Stalled downloads.** If a transfer is still queued at the remote user after 20 minutes (configurable), it's
  cancelled and Groovarr moves on to the next candidate.

## Library and files

- **ReplayGain is per track** (rsgain `custom` mode, track gain tags). Album gain would mean holding a file back
  until the whole album finished, which doesn't fit a track-level queue.
- **Edition collapsing picks the standard edition:** no deluxe or remaster in the name, not the clean version, and
  the earliest release. You can pick another from the dropdown. Spotify "singles" with 4 or more tracks count as EPs.
- **Monitored artists** only queue albums and EPs released after you started monitoring. New editions of a release
  you already know about are ignored.
- **Playlist file names** use `{artist} - {title}` (change it with `playlist_pattern`). Playlist-folder requests
  don't get a `cover.jpg`, since the folder mixes albums.
- **`.m3u8` order** follows the Spotify order, even when tracks finish out of order. Each new entry goes after its
  nearest earlier sibling that's already in the file.
- **Re-tagging adopted files** (existing files found by predicted path) is off by default, so Groovarr doesn't
  rewrite your files unless you ask.

## Security

- **Secrets** are encrypted with Fernet, using `/config/secret.key`. It's created on first run with mode 600. The
  API never returns secrets (forms show "saved" instead), and logs run through a redaction filter.
- **Sessions** use an HttpOnly, `SameSite=Strict` cookie. Every API call that changes something also needs the
  `X-Groovarr-Request: 1` header, which a browser won't send cross-site without a CORS preflight. That blocks
  cross-site request forgery without breaking reverse proxies that rewrite `Host`.
- **Failed logins** are limited to 5 per 5 minutes per IP.

## Spotify

- **Single-item catalog endpoints** with search limits of 10 or less. These keep working under Spotify's
  development-mode restrictions.

## v2: upgrades, Discover and the UI

- **Additive migrations plus a backup, not downgrade scripts.** The v2 migration only adds tables, so v1.1 can
  still read the database. Before migrating, Groovarr copies the database to `/config/backups/pre-v2-<timestamp>.db`
  and checks afterwards that no table or column disappeared. If a migration fails it restores the copy and starts on
  the old schema with an error banner. If the backup can't be written, it doesn't migrate at all. Rolling back
  means restoring that file (no `downgrade()`).
- **New settings are inert until you opt in.** Discover is off, so the daily task exists but does nothing. The UI
  settings only change the look.
- **Spotify is still the source of truth.** ListenBrainz and MusicBrainz only produce ideas. A suggestion is kept
  only if it can be found on Spotify (by exact name for artists, by edition-collapsed title plus artist for
  albums); everything else is discarded. Spotify's Recommendations and Related Artists endpoints are deprecated, so
  they aren't used.
- **Taste profile = owned tracks per artist.** The primary artist counts as 1 per track and featured artists as a
  quarter. Seeds are the top artists. A candidate's score is the sum over seeds of seed weight × ListenBrainz
  similarity, so artists similar to several of your favourites rise to the top.
- **Pages never call external APIs.** Discover and the dashboard read only the cache. Ownership and dismissals are
  applied when reading, so something you just added or dismissed disappears immediately, without waiting for the
  next refresh. Albums that are already queued count as owned.
- **Two lanes for Spotify.** Calls made for you run immediately. The Discover task's calls wait until none of yours
  are in flight, in small batches with a pause between them, through the same client throttle and 429 handling.
- **Dashboard numbers come from a cache.** Navidrome and slskd numbers refresh in the background every 45 seconds,
  the disk total every 15 minutes. A failed refresh keeps the last value and marks it stale, so the page never
  waits on a service that is down.
- **Previews use the Spotify embed.** No local audio and no `preview_url`, so there is nothing to host or license
  and no new keys. The cost is that clips are 30 seconds unless you're logged in to Spotify in that browser.
- **One theme source.** Colors, blur and motion come from shared tokens and a few wrapper components, and
  "Reduce effects" (also set automatically for low-power devices and `prefers-reduced-motion`) turns blur and
  animation off in one place.
