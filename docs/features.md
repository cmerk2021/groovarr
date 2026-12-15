# Features

**Searching and queueing**

- **Search-first home page.** Type a search, or paste a Spotify track, album, artist, or playlist link or URI.
- **Track-level queue.** Albums, playlists, and artists are split into single tracks and grouped under the request
  ("Album X: 9/12 done"). Every status change is logged in a timeline for that track.
- **Artist pages.** See the full discography with duplicate editions collapsed. Albums and EPs are selected by
  default. You can monitor an artist to queue their new releases automatically.
- **Playlists.** Send a request into a playlist folder, create or add to an `.m3u8` file (with relative paths), and
  optionally hard-link tracks you already own into the folder.

**Finding good files**

- **Smart matching.** Every file gets a score from 0 to 100 based on title, artist, album, track number, duration,
  format, bitrate, and the uploader's speed and queue. Files labelled live, karaoke, instrumental, remix, cover,
  demo, or acapella lose points, unless the Spotify title has that word too.
- **Album-folder preference.** If you request several tracks from one album, Groovarr first looks for a single
  Soulseek folder that has all of them. If there isn't a good one, it searches for each track on its own.
- **Approvals.** Close but uncertain matches wait for you to pick, with the score breakdown shown. Tracks with no
  usable match become **Unavailable**. You can **Watch** them and Groovarr will retry about once an hour.
- **Already-in-library check.** Groovarr looks for the Spotify ID first, then for the file path it would have
  created. Tracks you already have are never downloaded again.

**Keeping things running**

- **Handles outages.** Groovarr watches slskd, Navidrome, and Spotify. If one goes down, anything that needs it
  pauses (nothing is marked Failed) and picks up again when it's back. New downloads also pause when disk space is
  low. After a restart, in-progress downloads are matched back up with slskd.
- **Scheduled tasks.** Watch retries, library reconcile, lyrics re-check, monitored artists, scans, stale cleanup,
  and database backups. You can change the interval, turn each one off, run it now, and read its logs.
- **Live updates.** The UI updates on its own through a single Server-Sent Events stream.

**Managing your library**

- **File browser.** Open artist, album, disc, and playlist folders under `/music`. View `.lrc` lyrics, cover images,
  and audio metadata (stream info, tags, embedded art). You can delete files or whole folders. That also removes
  the tracks from Groovarr's library, so they don't show up as Missing, and cleans up `.m3u8` entries. A side panel
  shows disk usage per artist and album, and how full the disk is overall.
- **Logs and diagnostics.** There's a logs page, and one click builds a diagnostics bundle with secrets removed.
