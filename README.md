# Groovarr

**Search Spotify, download from Soulseek, and get a clean, tagged library in Navidrome.**

[Installation](docs/installation.md) · [Upgrading to v2](docs/upgrading.md) · [Configuration](docs/configuration.md) · [Features](docs/features.md) · [Spotify](docs/spotify.md) · [Soulseek](docs/soulseek.md) · [How it works](docs/how-it-works.md) · [Development](docs/development.md) · [Design decisions](docs/design-decisions.md) · [Uninstall](docs/uninstall.md) · [Screenshots](docs/screenshots.md)

[![Listed on Open Source Alternative](https://opensourcealternative.dev/badges/listed.svg)](https://opensourcealternative.dev/)

Groovarr is a self-hosted, *arr-style web app for people who run [slskd](https://github.com/slskd/slskd) and
[Navidrome](https://www.navidrome.org/) on a home server. You search Spotify (or paste a Spotify link).
Groovarr then:

1. finds matching files on Soulseek through slskd and scores them (lossless preferred),
2. downloads the best match and checks it (decodes cleanly, right length, not fake lossless),
3. files it as `/music/{Album Artist}/{Album}/{NN} {Title}.ext` and converts it to your library format,
4. tags it from Spotify metadata, with cover art, [lrclib](https://lrclib.net) lyrics (word-synced where available, with [lrc.red](https://lrc.red) as a fallback), and ReplayGain,
5. starts a Navidrome scan.

Day to day you only use the Groovarr web UI and Navidrome. You never need slskd's UI or the command line.

![Groovarr queue](docs/screenshots/queue.png)

## What's new in v2

- **A new look.** The whole UI is rebuilt on [HeroUI](https://www.heroui.com/) with a liquid-glass style: translucent
  surfaces, an adaptive blurred background (taken from the cover art on album, artist and track pages), subtle
  motion, a dark theme by default and an optional light one. It respects `prefers-reduced-motion`, has a
  **Reduce effects** setting, and falls back to solid surfaces on low-power devices. Every page keeps its name and
  URL.
- **Dashboard** (the new home page): library size, queue counts, downloads today, service health, a few
  Navidrome and slskd numbers, live activity, a "Needs attention" list with one-click actions, and a Discover row.
  It reads from one cached endpoint and never waits on your services; if one is down you see the last known value
  marked as stale.
- **Discover.** Suggestions of artists and albums you might like, built from the music you own. Turn it on in
  Settings → Discover. See [MusicBrainz and ListenBrainz](#musicbrainz-and-listenbrainz).
- **Previews** with the Spotify embed player on tracks, albums and suggestions.
- **Tabbed settings**, a **welcome intro and wizard** for the new settings, and an **About** page showing the app
  and schema versions.
- **Safe upgrades.** The database is backed up before migrating and restored automatically if anything fails. See
  [Upgrading to v2](docs/upgrading.md).

### Upgrading from v1.1

```bash
./setup.sh upgrade                                   # git pull, rebuild, restart
# or
git pull && docker compose up -d --build             # (docker compose pull && up -d for a published image)
```

Nothing breaks: the image name, compose file, port 8484, mounts, `.env` keys and stored settings are unchanged,
and new settings default to "no change" until you opt in. On the first v2 start Groovarr copies the database to
`/config/backups/pre-v2-<timestamp>.db`, runs additive-only migrations, and restores the backup (showing an error
banner instead of crashing) if a migration fails.

**Rolling back:** stop the container, pin the old image tag (for example `GROOVARR_IMAGE=...:1.1.0` in `.env`, or
check out the old version and rebuild), copy the backup over `config/groovarr.db` (delete `groovarr.db-wal` and
`groovarr.db-shm` next to it), and start again. Details in [Upgrading to v2](docs/upgrading.md).

### MusicBrainz and ListenBrainz

Discover asks [ListenBrainz](https://listenbrainz.org/) (similar artists, popular releases) and
[MusicBrainz](https://musicbrainz.org/) (artist ids, release groups) for ideas, then looks each one up on Spotify.
Spotify is still the only source for tags and downloads, and the only place Groovarr uses another metadata source.
No accounts or API keys are needed. Groovarr is a polite client: one daily background task, at most one
MusicBrainz request per second with the user agent `Groovarr/2.0 (+https://github.com/cmerk2021/groovarr)`, throttled
ListenBrainz calls, and Spotify lookups at a lower priority than your own searches. Results are cached; pages
never call these services. Nothing about your library leaves your server except artist names used as search terms.

### Previews and their limits

Preview buttons open the Spotify embed player (`open.spotify.com/embed`) in a popover, one at a time, loaded only
when you click. Without being logged in to Spotify **in that browser** the embed plays a 30-second clip. Groovarr
doesn't play audio itself and doesn't use Spotify's `preview_url`. Browsers need to be able to reach
`open.spotify.com` for this to work.

## Quickstart

You need Docker with Compose, a running slskd and Navidrome, and a free [Spotify developer app](docs/spotify.md).

```bash
git clone https://github.com/<you>/groovarr.git
cd groovarr
./setup.sh
```

Then open `http://<server>:8484` and follow the setup wizard. See [Installation](docs/installation.md) for details
and manual Docker Compose, or set `GROOVARR_MOCK_SERVICES=true` to try it without any services.

## License

[MIT](LICENSE)
