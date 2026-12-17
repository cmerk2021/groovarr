# Groovarr

**Search Spotify, download from Soulseek, and get a clean, tagged library in Navidrome.**

[Installation](docs/installation.md) · [Configuration](docs/configuration.md) · [Features](docs/features.md) · [Spotify](docs/spotify.md) · [Soulseek](docs/soulseek.md) · [How it works](docs/how-it-works.md) · [Development](docs/development.md) · [Design decisions](docs/design-decisions.md) · [Uninstall](docs/uninstall.md) · [Screenshots](docs/screenshots.md)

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
