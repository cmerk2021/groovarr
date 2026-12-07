from app.services import m3u8
from app.services.m3u8 import M3UEntry, insert_entry, parse, relative_entry_path, render


def test_relative_paths_from_music_root(tmp_path):
    pl = tmp_path / "Mix.m3u8"
    assert relative_entry_path(pl, tmp_path / "Artist" / "Album" / "01 Song.flac") == "Artist/Album/01 Song.flac"


def test_relative_paths_for_nested_playlist(tmp_path):
    pl = tmp_path / "sub" / "Mix.m3u8"
    assert relative_entry_path(pl, tmp_path / "Artist" / "x.mp3") == "../Artist/x.mp3"


def test_roundtrip():
    entries = [M3UEntry("A/x.flac", 200, "A - x"), M3UEntry("B/y.mp3", 100, "B - y")]
    assert parse(render(entries)) == entries


def test_parse_tolerates_plain_m3u_and_bom():
    assert parse("\ufeffA/x.flac\n# comment\nB\\y.mp3\n") == [M3UEntry("A/x.flac"), M3UEntry("B/y.mp3")]


def test_insert_keeps_source_order():
    e = [M3UEntry("a"), M3UEntry("c")]
    out, added = insert_entry(e, M3UEntry("b"), predecessors={"a"}, successors={"c"})
    assert added and [x.path for x in out] == ["a", "b", "c"]
    out, _ = insert_entry(e, M3UEntry("z"), successors={"c"})
    assert [x.path for x in out] == ["a", "z", "c"]
    out, _ = insert_entry(e, M3UEntry("q"))
    assert [x.path for x in out] == ["a", "c", "q"]


def test_insert_dedupes():
    e = [M3UEntry("a")]
    out, added = insert_entry(e, M3UEntry("a"))
    assert not added and out == e


def test_add_track_creates_then_appends(tmp_path):
    t1 = tmp_path / "Art" / "Alb" / "01 One.flac"
    t2 = tmp_path / "Art" / "Alb" / "02 Two.flac"
    assert m3u8.add_track(tmp_path, "My Mix", t1, 180, "Art - One")
    assert m3u8.add_track(tmp_path, "My Mix.m3u8", t2, 200, "Art - Two", predecessor_paths=[t1])
    assert not m3u8.add_track(tmp_path, "My Mix", t2, 200, "Art - Two")
    text = (tmp_path / "My Mix.m3u8").read_text()
    assert text.startswith("#EXTM3U")
    assert "Art/Alb/01 One.flac\n#EXTINF:200,Art - Two\nArt/Alb/02 Two.flac" in text
    assert m3u8.list_playlists(tmp_path) == [{"name": "My Mix", "file": "My Mix.m3u8", "tracks": 2}]


def test_playlist_name_cannot_escape_root(tmp_path):
    p = m3u8.playlist_file(tmp_path, "../../evil")
    assert p.parent == tmp_path
