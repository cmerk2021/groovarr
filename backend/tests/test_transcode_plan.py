from app.services.audio import AudioInfo
from app.services.transcode import plan_transcode


def info(codec, bitrate=None, lossless=None):
    return AudioInfo(codec=codec, format_name="", duration=200, bitrate=bitrate, sample_rate=44100, channels=2, bits=16)


def test_lossless_to_mp3_320():
    p = plan_transcode(info("flac", 900), "flac", "mp3_320")
    assert p.action == "transcode" and p.ext == "mp3" and "320k" in p.args


def test_never_transcode_upward_bitrate_capped():
    p = plan_transcode(info("aac", 256), "m4a", "mp3_320")
    assert p.action == "transcode" and p.bitrate == 256 and "256k" in p.args
    p = plan_transcode(info("mp3", 200), "mp3", "opus_160", skip_if_matching=True)
    assert p.bitrate == 160
    p = plan_transcode(info("vorbis", 128), "ogg", "opus_160")
    assert p.bitrate == 128


def test_skip_if_matching():
    p = plan_transcode(info("mp3", 320), "mp3", "mp3_320", skip_if_matching=True)
    assert p.action == "copy" and p.ext == "mp3"
    p = plan_transcode(info("mp3", 320), "mp3", "mp3_320", skip_if_matching=False)
    assert p.action == "transcode"
    p = plan_transcode(info("flac", 900), "flac", "flac")
    assert p.action == "copy"


def test_lossy_never_wrapped_in_flac():
    p = plan_transcode(info("mp3", 320), "mp3", "flac")
    assert p.action == "copy" and p.ext == "mp3"


def test_wav_alac_to_flac():
    assert plan_transcode(info("pcm_s16le", 1411), "wav", "flac").ext == "flac"
    assert plan_transcode(info("alac", 900), "m4a", "flac").action == "transcode"


def test_v0_from_lossy_below_256_uses_cbr_cap():
    p = plan_transcode(info("aac", 192), "m4a", "mp3_v0")
    assert "-b:a" in p.args and "192k" in p.args
    p = plan_transcode(info("flac", 900), "flac", "mp3_v0")
    assert "-q:a" in p.args


def test_keep_and_custom():
    assert plan_transcode(info("flac", 900), "flac", "keep").action == "copy"
    p = plan_transcode(info("flac", 900), "flac", "custom", custom_args="-c:a libvorbis -q:a 6", custom_ext="ogg")
    assert p.action == "transcode" and p.ext == "ogg" and p.args == ["-c:a", "libvorbis", "-q:a", "6"]


def test_aac_and_opus_outputs():
    assert plan_transcode(info("flac", 900), "flac", "aac_256").ext == "m4a"
    assert plan_transcode(info("flac", 900), "flac", "opus_160").ext == "opus"
