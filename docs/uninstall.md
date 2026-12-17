# Uninstall

```bash
./setup.sh uninstall          # shows what will be removed, then asks you to type 'uninstall'
./setup.sh uninstall --yes    # skips the prompt
```

## What gets removed

- the Groovarr container, its Compose network, and its image
- the Groovarr config folder (database, cache, key, logs, and backups)
- `.env` and `docker-compose.yml`

## What's left alone

- your music library, including every audio file, `.m3u8`, `.lrc`, `.elrc`, and `cover.jpg`
- slskd's downloads folder
- `/music-originals`
- slskd and Navidrome, and their settings

As a safety check, the config folder is only deleted if it looks like Groovarr's own (it has `groovarr.db` or
`secret.key` in it) and holds none of your other folders.
