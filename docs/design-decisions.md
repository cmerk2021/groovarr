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
