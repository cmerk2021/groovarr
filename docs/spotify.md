# Spotify

Groovarr uses **your own** Spotify app and never asks you to log in to Spotify. That keeps things simple, but it
comes with limits.

## What works

- Public playlists, albums, artists, and tracks.

## What doesn't

- **Private playlists and Liked Songs.** Make the playlist public, or copy its tracks into a public playlist of
  your own.
- **Playlists made by Spotify**, like *Discover Weekly* or *Today's Top Hits*. Spotify hides these from apps
  created after November 2024 and reports them as "not found". Groovarr tells you this in the UI when it happens.

## Getting credentials

1. Go to <https://developer.spotify.com/dashboard> and create an app.
2. Use any redirect URI. Groovarr never uses it.
3. Copy the Client ID and Client Secret into the setup wizard.

Spotify metadata is cached in the database. If Spotify rate-limits Groovarr, it waits as long as the `Retry-After`
header says.
