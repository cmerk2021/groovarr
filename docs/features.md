# Features

**Dashboard and Discover (v2)**

- **Dashboard.** The home page: library size, queue counts, downloads today, service health, a few Navidrome and
  slskd numbers, what is downloading right now, items that need attention (with retry, re-queue, forget, watch and
  approve actions), and a row of suggestions. The old search page is "Add music" in the sidebar, and its search box
  also appears in the dashboard header.
- **Discover.** Artist and album suggestions based on how many tracks of each artist you own, with the reason
  ("Because you have Radiohead"). "Not interested" is remembered. Adding opens a small confirm popover with a
  destination, an optional `.m3u8` playlist and, for artists, a Monitor toggle. Off until you enable it in
  Settings → Discover.
- **Previews.** The Spotify embed player on tracks, albums and suggestions (30 seconds unless you're logged in to
  Spotify in that browser).
- **Appearance.** Liquid-glass theme, dark by default, optional light theme, adaptive cover-art backgrounds, and a
  Reduce effects option (also applied automatically on low-power devices and with `prefers-reduced-motion`).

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

**Lyrics**

- **Word-synced lyrics.** When word timings exist, Groovarr saves them as Enhanced LRC in a `.elrc` file next to the
  track (replacing the `.lrc`). [Navidrome](https://www.navidrome.org/) reads `.elrc` ahead of `.lrc` by default,
  so clients that support it can highlight lyrics word by word. Songs without word timings keep a plain `.lrc`.
  Turn this off with `LYRICS_WORD_SYNC=false` or in Settings → Library.
- **Sources.** [lrclib](https://lrclib.net) is the primary source (including its word-synced records). If lrclib has
  no lyrics, or none with word timings, [lrc.red](https://lrc.red) is tried next, looked up by ISRC when Spotify
  provides one. The first source that has word timings wins; line-synced beats plain.
- **Embedded tags.** In `both` mode the file's lyrics tag holds ordinary line-synced LRC, because many players show
  the `<00:01.23>` word stamps as text. In `embed`-only mode there is no sidecar to carry the word timings, so the
  tag holds the Enhanced LRC instead.
- **Upgrading an existing library.** The first time Groovarr 1.1 starts on a library that already has tracks, it asks
  whether to scan the whole library and upgrade every song it can to `.elrc`. The scan runs in the background, is
  throttled to be polite to the lyric services (a large library takes a while), and resumes where it left off if
  Groovarr restarts. Choosing "Not now" is fine: you can run it any time from Settings → Library, or from the
  Tasks page ("Word-synced lyrics scan"). It also renames any existing `.lrc` that already contains word stamps.
  The daily/weekly/monthly lyrics re-check still looks for missing and plain lyrics and picks up word-synced
  lyrics when it finds them; run the scan again to re-check songs that only have line-synced lyrics.

**Keeping things running**

- **Handles outages.** Groovarr watches slskd, Navidrome, and Spotify. If one goes down, anything that needs it
  pauses (nothing is marked Failed) and picks up again when it's back. New downloads also pause when disk space is
  low. After a restart, in-progress downloads are matched back up with slskd.
- **Scheduled tasks.** Watch retries, library reconcile, lyrics re-check, monitored artists, Discover refresh, scans,
  stale cleanup, and database backups. You can change the interval, turn each one off, run it now, and read its logs.
- **Live updates.** The UI updates on its own through a single Server-Sent Events stream.

**Managing your library**

- **File browser.** Open artist, album, disc, and playlist folders under `/music`. View `.lrc` and `.elrc` lyrics, cover images,
  and audio metadata (stream info, tags, embedded art). You can delete files or whole folders. That also removes
  the tracks from Groovarr's library, so they don't show up as Missing, and cleans up `.m3u8` entries. A side panel
  shows disk usage per artist and album, and how full the disk is overall.
- **Logs and diagnostics.** There's a logs page, and one click builds a diagnostics bundle with secrets removed.
