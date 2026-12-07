from app.services.spotify import album_category, collapse_editions, edition_key, parse_spotify_link

ID = "4uLU6hMCjMI75M1A2tKUQC"


def test_parse_links():
    assert parse_spotify_link(f"https://open.spotify.com/track/{ID}?si=abc") == ("track", ID)
    assert parse_spotify_link(f"https://open.spotify.com/intl-de/album/{ID}") == ("album", ID)
    assert parse_spotify_link(f"spotify:artist:{ID}") == ("artist", ID)
    assert parse_spotify_link(f"spotify:user:bob:playlist:{ID}") == ("playlist", ID)
    assert parse_spotify_link("radiohead ok computer") is None


def test_edition_key_collapses_variants():
    k = edition_key("OK Computer")
    assert edition_key("OK Computer (Deluxe Edition)") == k
    assert edition_key("OK Computer - 2017 Remaster") == k
    assert edition_key("OK Computer [Explicit]") == k


def test_album_category():
    assert album_category({"album_group": "album"}) == "album"
    assert album_category({"album_group": "single", "total_tracks": 5}) == "ep"
    assert album_category({"album_group": "single", "total_tracks": 1}) == "single"
    assert album_category({"album_group": "compilation"}) == "compilation"
    assert album_category({"album_group": "appears_on", "album_type": "album"}) == "appears_on"


def test_collapse_prefers_standard_edition_and_defaults():
    albums = [
        {"id": "1", "name": "Record (Deluxe Edition)", "album_group": "album", "release_date": "2021-01-01"},
        {"id": "2", "name": "Record", "album_group": "album", "release_date": "2020-01-01"},
        {"id": "3", "name": "Record (Clean)", "album_group": "album", "release_date": "2020-01-01"},
        {"id": "4", "name": "Hit", "album_group": "single", "total_tracks": 1, "release_date": "2019-01-01"},
        {"id": "5", "name": "Guest Spot", "album_group": "appears_on", "release_date": "2018-01-01"},
    ]
    rel = collapse_editions(albums)
    record = next(r for r in rel if r["category"] == "album")
    assert record["preferred"]["id"] == "2" and len(record["editions"]) == 3
    assert record["default_checked"]
    assert not next(r for r in rel if r["category"] == "single")["default_checked"]
    assert not next(r for r in rel if r["category"] == "appears_on")["default_checked"]
