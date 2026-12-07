from app.utils.normalize import (
    build_search_query,
    contains_phrase,
    core_title,
    normalize,
    parse_filename,
    similarity,
    strip_feat,
)


def test_normalize_basic():
    assert normalize("Beyoncé & JAY-Z") == "beyonce and jay z"
    assert normalize("  Don't  Stop!! ") == "dont stop"
    assert normalize(None) == ""


def test_strip_feat_variants():
    assert strip_feat("Song (feat. Someone)") == "Song"
    assert strip_feat("Song [ft. A & B]") == "Song"
    assert strip_feat("Song feat. Someone Else") == "Song"
    assert strip_feat("Song (with Friend)") == "Song"


def test_core_title_removes_edition_noise():
    assert core_title("Bohemian Rhapsody - Remastered 2011") == "Bohemian Rhapsody"
    assert core_title("Song - 2015 Remaster") == "Song"
    assert core_title("Track (Deluxe Edition)") == "Track"
    assert core_title("Track - Radio Edit") == "Track"
    # keep meaningful parentheticals
    assert core_title("Song (Acoustic)") == "Song (Acoustic)"


def test_similarity():
    assert similarity("hello world", "hello world") == 1.0
    assert similarity("hello world", "world hello") > 0.9
    assert similarity("completely different", "nothing alike here") < 0.5
    assert similarity("", "x") == 0.0


def test_contains_phrase_word_boundaries():
    assert contains_phrase("the live show", "live")
    assert not contains_phrase("alive and well", "live")


def test_parse_filename_backslash_paths():
    p = parse_filename("@@abcde\\Music\\Artist\\Album (2020)\\03 - Song Name.flac")
    assert p.ext == "flac"
    assert p.track_number == 3
    assert p.title_guess == "Song Name"
    assert p.directory_parts[-1] == "Album (2020)"
    assert p.basename == "03 - Song Name.flac"


def test_parse_filename_variants():
    assert parse_filename("Artist - Album/01. Intro.mp3").track_number == 1
    assert parse_filename("x/1-05 Song.flac").track_number == 5
    assert parse_filename("x/1-05 Song.flac").disc_number == 1
    assert parse_filename("x/CD2 - 07 Song.flac").disc_number == 2
    p = parse_filename("x/Artist - Song Title.mp3")
    assert p.track_number is None and p.title_guess == "Song Title"
    p = parse_filename("x/105 Song.flac")
    assert (p.disc_number, p.track_number) == (1, 5)
    assert parse_filename("x/1999.flac").track_number is None  # a year is not a track number


def test_build_search_query_dedupes_and_strips():
    assert build_search_query("AC/DC", "Back In Black") == "ac dc back in black"
    assert build_search_query("Muse", "Muse Uprising") == "muse uprising"
