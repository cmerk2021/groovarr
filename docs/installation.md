# Installation

## Quickstart with setup.sh

You need:

- Docker with the Compose plugin
- slskd and Navidrome, already running
- a free Spotify developer app (see [Spotify](spotify.md))

```bash
git clone https://github.com/<you>/groovarr.git
cd groovarr
./setup.sh
```

The script will:

- check that Docker and Compose are installed
- look for your slskd and Navidrome containers and offer to reuse their music and downloads folders, join their
  Docker network, and run as the same user and group
- ask for anything it's missing (press Enter to accept the default)
- test your slskd, Navidrome, and Spotify credentials
- write `.env` (readable only by you) and `docker-compose.yml`, build the image, and start it

When it's done, open `http://<server>:8484`. The setup wizard has three steps:

1. Create your admin account.
2. Connect Navidrome, slskd, and Spotify. Each one has a **Test** button.
3. Pick your library format, ReplayGain target, folder layout, and lyrics mode.

You can run the wizard again any time from **Settings**.

### Upgrading

Run `./setup.sh upgrade` (or `git pull && docker compose up -d --build`). See [Upgrading to v2](upgrading.md).

### Running setup.sh again

It's safe to re-run. If a `.env` already exists, you can keep it, change a few values, or start over.

For scripts and automation, use `./setup.sh --non-interactive`. It reads everything from environment variables, and
`MUSIC_PATH` and `DOWNLOADS_PATH` are required. `./setup.sh --help` lists the rest.

### Trying it without slskd, Navidrome, or Spotify

Set `GROOVARR_MOCK_SERVICES=true`. Groovarr then uses built-in fake versions of all three, with a small demo
catalog. The downloads are generated audio files, so the whole pipeline still runs for real.

## Manual Docker Compose

```bash
cp .env.example .env    # then set MUSIC_PATH, DOWNLOADS_PATH, PUID/PGID, and so on
chmod 600 .env
docker compose up -d --build
```

The included `docker-compose.yml` builds the image from this repo. If you'd rather use a published image, set
`GROOVARR_IMAGE=ghcr.io/<owner>/groovarr:latest` and delete the `build:` line. Images are built for amd64 and arm64.

If slskd and Navidrome run in Docker, Groovarr has to be on the same Docker network so it can reach them at
`http://slskd:5030` and `http://navidrome:4533`. Uncomment the `networks:` block in the compose file, or let
`setup.sh` add it for you.

Next: [Configuration](configuration.md).
