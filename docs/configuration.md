# Configuration

Most of these only matter the first time Groovarr starts. After that, everything lives in the database and you
change it in the web UI under **Settings**.

## Folders

| Inside the container | What it is | Required |
|---|---|---|
| `/config` | Groovarr's database, Spotify cache, encryption key, temp files, and backups | yes |
| `/music` | Your library. This must be the **same folder Navidrome scans** | yes |
| `/downloads` | **slskd's downloads folder**, the same one on the host that slskd writes to | yes |
| `/music-originals` | Optional archive for lossless originals. Turn it on in Settings → Library | no |

### PUID and PGID

The container starts as root, then switches to `PUID:PGID` right away (same as linuxserver.io images). It only
changes ownership of `/config`, never your library.

Pick IDs that can read slskd's downloads and write to your music folder. Usually that means the same IDs slskd and
Navidrome run as. `setup.sh` can find and copy them for you. `UMASK` (default `002`) sets the permissions on new files.

### Path mapping

slskd might store downloads at a different path inside its own container, like `/app/downloads`. That's fine, as
long as it's the same host folder you mount into Groovarr as `/downloads`.

Groovarr normally finds finished files by name, so you usually don't need to do anything. Only set
**slskd download path** (`SLSKD_DOWNLOAD_PATH`) if slskd reports file locations that differ from `/downloads`.
The slskd **Test** button shows which path slskd uses.

## Environment variables

| Variable | Default | What it does |
|---|---|---|
| `PUID` / `PGID` | `1000` | User and group the app runs as |
| `UMASK` | `002` | Permissions for new files |
| `TZ` | `UTC` | Time zone |
| `GROOVARR_PORT` | `8484` | Port for the web UI |
| `GROOVARR_IMAGE` | `groovarr:local` | Image to run. `groovarr:local` builds from source |
| `CONFIG_PATH` | `./config` | Host folder mounted at `/config` |
| `MUSIC_PATH` | none | Host music library, mounted at `/music` |
| `DOWNLOADS_PATH` | none | Host slskd downloads folder, mounted at `/downloads` |
| `ORIGINALS_PATH` | none | Optional host folder mounted at `/music-originals` |
| `SLSKD_URL` | `http://slskd:5030` | Where slskd is |
| `SLSKD_API_KEY` | none | slskd API key (recommended) |
| `SLSKD_USERNAME` / `SLSKD_PASSWORD` | none | Only used if you don't set an API key |
| `SLSKD_DOWNLOAD_PATH` | none | slskd's own downloads path, if it differs from `/downloads` |
| `SLSKD_SHARE_SCAN` | `false` | Ask slskd to rescan its shares after each import |
| `NAVIDROME_URL` | `http://navidrome:4533` | Where Navidrome is (a sub-path is fine) |
| `NAVIDROME_USERNAME` / `NAVIDROME_PASSWORD` | none | Navidrome login, used for the Subsonic API |
| `SPOTIFY_CLIENT_ID` / `SPOTIFY_CLIENT_SECRET` | none | Credentials for your Spotify app |
| `SPOTIFY_MARKET` | `US` | Country code used to check availability |
| `LIBRARY_FORMAT` | `keep` | `mp3_320`, `mp3_v0`, `aac_256`, `opus_160`, `flac`, or `keep` (don't convert) |
| `REPLAYGAIN_TARGET` | `-14` | Loudness target in LUFS |
| `FOLDER_PATTERN` | `{albumartist}/{album}/{discfolder}/{track} {title}` | How the library is laid out |
| `LYRICS_MODE` | `both` | `both`, `embed`, `sidecar`, or `off` |
| `LYRICS_WORD_SYNC` | `true` | Save word-synced lyrics as `.elrc` when available (see [Features](features.md)) |
| `MIN_FREE_GB` | `5` | Stop starting new downloads below this much free space |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, or `ERROR` |
| `GROOVARR_COOKIE_SECURE` | `auto` | `auto` marks the login cookie Secure when you use HTTPS, including behind a proxy |
| `GROOVARR_MOCK_SERVICES` | `false` | Use fake services for demos and testing |

## Folder pattern

`FOLDER_PATTERN` can use these tokens:

| Token | Value |
|---|---|
| `{albumartist}` | Album artist |
| `{artist}`, `{artists}` | Track artist, or all track artists |
| `{album}`, `{title}` | Album and track title |
| `{track}` | Track number, two digits |
| `{tracknumber}`, `{totaltracks}` | Track number and total tracks |
| `{disc}` | Disc number |
| `{discfolder}` | `Disc N`, only when the album has more than one disc |
| `{year}` | Release year |
| `{playlist}` | Playlist name |

Each `/` in the pattern is exactly one folder level. A value can't sneak in extra folders. Characters that aren't
allowed in file names are cleaned up.
