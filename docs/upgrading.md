# Upgrading to Groovarr v2

v2 is a drop-in upgrade. Your image name, compose file, port, mounts, `.env` keys and saved settings all keep
working. Nothing in your music library is touched.

## How to upgrade

```bash
./setup.sh upgrade          # git pull, rebuild, restart
```

or by hand:

```bash
git pull && docker compose up -d --build          # built from this repo
docker compose pull && docker compose up -d       # using a published image (GROOVARR_IMAGE)
```

Running `./setup.sh` on an existing install also offers "Upgrade" before anything else. `uninstall` and the other
subcommands are unchanged.

## What happens on the first v2 start

1. Groovarr copies the SQLite database to `/config/backups/pre-v2-<timestamp>.db` (online, WAL-safe).
2. It runs the migrations. They are **additive only**: new tables are added, nothing is dropped, renamed or
   altered, so v1.1 can still read the database. Groovarr verifies this after migrating.
3. If anything fails, the backup is restored automatically, the old schema is kept, and Groovarr starts anyway
   with an error banner explaining what happened. (If the backup itself can't be written, the migration is not
   attempted.)
4. The app version (2.0.0) and schema version are recorded in the database and shown on the **About** page.

New settings default to values that change no existing behavior: Discover is **off**, the theme is dark, and the
dashboard is simply a new front page. The first time each admin signs in after upgrading they see a short
"Welcome to Groovarr v2" intro and an optional wizard that only covers the new settings.

## Rolling back

The migrations are additive, so every v1.1 table and column is still there. But the database now records a schema
revision that v1.1 doesn't know, and v1.1 refuses to start on it. So a rollback needs the pre-v2 backup:

```bash
docker compose down
# 1. pin the previous image
#    in .env:  GROOVARR_IMAGE=ghcr.io/<owner>/groovarr:1.1.0   (or rebuild your old checkout: git checkout v1.1.0)
# 2. restore the pre-v2 database
cp ./config/backups/pre-v2-<timestamp>.db ./config/groovarr.db
rm -f ./config/groovarr.db-wal ./config/groovarr.db-shm
docker compose up -d
```

Anything you queued or changed after upgrading is lost when you restore the backup. Your music files are never
affected either way.

## Notes

- **Discover** uses ListenBrainz and MusicBrainz (no accounts or keys) to find suggestions, then matches them on
  Spotify. It runs once a day, slowly, and only when you turn it on in Settings → Discover.
- **Previews** are the Spotify embed player (a 30-second clip unless you are logged in to Spotify in that browser).
  Groovarr never plays audio itself.
