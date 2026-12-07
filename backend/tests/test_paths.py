import pytest

from app.utils.paths import (
    PathTraversalError,
    TrackMeta,
    build_relative_path,
    ensure_within,
    map_remote_path,
    safe_join,
    sanitize_component,
    validate_pattern,
)

DEFAULT = "{albumartist}/{album}/{discfolder}/{track} {title}"


def meta(**kw):
    base = dict(title="Song", artists=["Artist"], album="Album", album_artist="Artist", track_number=3,
                disc_number=1, total_discs=1, total_tracks=10, release_date="2020-01-02")
    base.update(kw)
    return TrackMeta(**base)


def test_default_layout_single_disc():
    assert build_relative_path(DEFAULT, meta(), "flac") == "Artist/Album/03 Song.flac"


def test_multi_disc_gets_disc_folder():
    assert build_relative_path(DEFAULT, meta(disc_number=2, total_discs=2), "mp3") == "Artist/Album/Disc 2/03 Song.mp3"


def test_features_never_create_folders():
    m = meta(artists=["Main", "Guest"], album_artist="Main", title="Song (feat. Guest)")
    assert build_relative_path(DEFAULT, m, "flac").startswith("Main/Album/")


def test_tokens_cannot_add_directory_levels():
    m = meta(album_artist="AC/DC", album="Back/In/Black", title="../../etc/passwd")
    p = build_relative_path(DEFAULT, m, "flac")
    assert p.count("/") == 2
    assert ".." not in p.split("/")


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("What? Why: Because", "What Why - Because"),
        ('Say "Hi"', "Say 'Hi'"),
        ("a<b>c|d*e", "a_b_c_d_e"),
        ("  trailing dots... ", "trailing dots"),
        ("..", "_"),
        ("", "_"),
        ("CON", "CON_"),
        (".hidden", "hidden"),
    ],
)
def test_sanitize_component(raw, expected):
    assert sanitize_component(raw) == expected


def test_sanitize_truncates_long_utf8():
    s = sanitize_component("é" * 300)
    assert len(s.encode()) <= 180
    s.encode().decode()  # still valid utf-8


def test_empty_year_token_is_tidied():
    assert build_relative_path("{albumartist}/{year} - {album}/{track} {title}", meta(release_date=None), "flac") == \
        "Artist/Album/03 Song.flac"


def test_validate_pattern():
    validate_pattern(DEFAULT)
    for bad in ("", "/abs/{title}", "{albumartist}/../{title}", "{nope}/{title}", "{albumartist}/{album}"):
        with pytest.raises(ValueError):
            validate_pattern(bad)


def test_safe_join(tmp_path):
    assert safe_join(tmp_path, "a/b.flac") == tmp_path / "a" / "b.flac"
    for bad in ("../x", "a/../../x", "/etc/passwd", "C:/windows", "..\\x"):
        with pytest.raises(PathTraversalError):
            safe_join(tmp_path, bad)


def test_ensure_within_resolves_symlinks(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("x")
    link = root / "link"
    link.symlink_to(outside)
    with pytest.raises(PathTraversalError):
        ensure_within(root, link)


def test_map_remote_path(tmp_path):
    assert map_remote_path("/app/downloads/Album/x.flac", "/app/downloads", tmp_path) == tmp_path / "Album" / "x.flac"
    with pytest.raises(PathTraversalError):
        map_remote_path("/app/downloads/../../etc/x", "/app/downloads", tmp_path)
