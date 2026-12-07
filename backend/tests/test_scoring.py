from app.services.matching import best_folder, files_from_responses, rank_for_track
from app.services.scoring import ScoringConfig, SlskFile, TrackTarget, score_file, suspect_fake_lossless

CFG = ScoringConfig(duration_tolerance=5, min_lossy_bitrate=256)


def target(**kw):
    base = dict(title="Paranoid Android", artists=["Radiohead"], album="OK Computer", album_artist="Radiohead",
                track_number=2, disc_number=1, duration_ms=383_000)
    base.update(kw)
    return TrackTarget(**base)


def f(name, **kw):
    base = dict(username="u", filename=name, size=40_000_000, extension=name.rsplit(".", 1)[-1], length=383,
                upload_speed=2_000_000, free_slot=True, queue_length=0)
    base.update(kw)
    return SlskFile(**base)


PERFECT = "@@x\\Music\\Radiohead\\OK Computer\\02 - Paranoid Android.flac"


def test_perfect_flac_scores_high():
    r = score_file(target(), f(PERFECT), CFG)
    assert r.ok and r.score >= 95


def test_lossless_preferred_over_lossy():
    flac = score_file(target(), f(PERFECT), CFG).score
    mp3 = score_file(target(), f(PERFECT.replace(".flac", ".mp3"), bitrate=320, size=15_000_000), CFG).score
    assert flac > mp3 >= 80


def test_lossy_below_minimum_rejected():
    r = score_file(target(), f(PERFECT.replace(".flac", ".mp3"), bitrate=192), CFG)
    assert not r.ok and "below minimum" in (r.rejected or "")


def test_vbr_v0_accepted():
    r = score_file(target(), f(PERFECT.replace(".flac", ".mp3"), bitrate=245, is_vbr=True), CFG)
    assert r.ok


def test_non_audio_rejected():
    assert not score_file(target(), f("x\\cover.jpg"), CFG).ok


def test_wrong_title_rejected_even_with_right_artist_album():
    r = score_file(target(), f("x\\Radiohead\\OK Computer\\03 - Subterranean Homesick Alien.flac"), CFG)
    assert not r.ok


def test_duration_far_off_heavily_penalized():
    good = score_file(target(), f(PERFECT), CFG).score
    off = score_file(target(), f(PERFECT, length=383 + 60), CFG)
    assert off.score < 60 and good - off.score >= 50


def test_duration_unknown_is_neutral():
    r = score_file(target(), f(PERFECT, length=None), CFG)
    assert r.ok and 85 <= r.score < 100


def test_keyword_penalty_live():
    r = score_file(target(), f("x\\Radiohead\\Live at Glastonbury\\02 - Paranoid Android (Live).flac"), CFG)
    assert r.score < 80 and r.breakdown.get("keywords", 0) < 0


def test_keyword_not_penalized_when_in_spotify_title():
    t = target(title="Paranoid Android - Live")
    r = score_file(t, f("x\\Radiohead\\Live\\02 - Paranoid Android (Live).flac"), CFG)
    assert "keywords" not in r.breakdown


def test_remix_and_karaoke_penalized():
    for kw in ("Remix", "Karaoke Version", "Instrumental", "Cover", "Demo", "Acapella"):
        r = score_file(target(), f(f"x\\Radiohead\\OK Computer\\02 - Paranoid Android ({kw}).flac"), CFG)
        assert r.breakdown.get("keywords", 0) <= -25, kw


def test_featuring_and_remaster_noise_tolerated():
    t = target(title="Paranoid Android - Remastered 2017")
    assert score_file(t, f(PERFECT), CFG).score >= 90


def test_track_number_mismatch_small_penalty():
    r = score_file(target(), f("x\\Radiohead\\OK Computer\\07 - Paranoid Android.flac"), CFG)
    assert r.breakdown["track_number"] < 0 and r.score >= 80


def test_fake_lossless_suspected():
    tiny = f(PERFECT, size=383 * 320 * 1000 // 8)  # 320 kbps worth of bytes in a .flac
    assert suspect_fake_lossless(tiny)
    r = score_file(target(), tiny, CFG)
    assert r.breakdown.get("fake_lossless") == -15


def test_peer_quality_matters():
    fast = score_file(target(), f(PERFECT), CFG).score
    slow = score_file(target(), f(PERFECT, free_slot=False, upload_speed=10_000, queue_length=50), CFG).score
    assert fast > slow


def test_locked_rejected():
    assert not score_file(target(), f(PERFECT, locked=True), CFG).ok


def test_rank_orders_and_dedupes():
    files = [f(PERFECT.replace(".flac", ".mp3"), bitrate=320), f(PERFECT), f(PERFECT)]
    ranked = rank_for_track(target(), files, CFG)
    assert len(ranked) == 2 and ranked[0].file.ext == "flac"


def test_files_from_responses_filters_blacklist_and_non_audio():
    responses = [{"username": "a", "uploadSpeed": 1, "hasFreeUploadSlot": True, "queueLength": 0,
                  "files": [{"filename": "x\\1.flac", "size": 1}, {"filename": "x\\cover.jpg", "size": 1},
                            {"filename": "x\\2.flac", "size": 1}]}]
    out = files_from_responses(responses, {("a", "x\\2.flac")})
    assert [x.filename for x in out] == ["x\\1.flac"]


def test_album_folder_grouping_prefers_single_user_folder():
    t1 = target()
    t2 = target(title="Karma Police", track_number=6, duration_ms=264_000)
    t3 = target(title="No Surprises", track_number=10, duration_ms=229_000)
    folder = "@@a\\Radiohead\\OK Computer (1997)\\"
    files = [
        f(folder + "02 - Paranoid Android.flac", username="alice"),
        f(folder + "06 - Karma Police.flac", username="alice", length=264),
        f(folder + "10 - No Surprises.flac", username="alice", length=229),
        f(folder + "01 - Airbag.flac", username="alice", length=284),  # extra tracks are ignored
        f("@@b\\misc\\Karma Police.mp3", username="bob", length=264, bitrate=320),
    ]
    m = best_folder([t1, t2, t3], files, CFG, floor=40)
    assert m is not None and m.username == "alice"
    assert m.coverage == 1.0
    assert {i: a.file.filename.rsplit("\\", 1)[-1] for i, a in m.assignments.items()} == {
        0: "02 - Paranoid Android.flac", 1: "06 - Karma Police.flac", 2: "10 - No Surprises.flac"}


def test_album_folder_none_when_coverage_too_low():
    t1, t2, t3 = target(), target(title="Karma Police", track_number=6), target(title="Lucky", track_number=11)
    files = [f("@@a\\Radiohead\\OK Computer\\02 - Paranoid Android.flac", username="alice")]
    assert best_folder([t1, t2, t3], files, CFG, floor=40) is None
