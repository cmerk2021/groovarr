"""Transcode planning and execution.

Rules:
  * every source is brought to the target format, lossy sources included;
  * never transcode upward: output bitrate is capped at the source's bitrate;
  * a lossy source is never wrapped into a lossless container (FLAC target keeps the lossy file);
  * when ``skip_if_matching`` is on, a source already in the target codec at or below the
    target bitrate is copied untouched.
"""

from __future__ import annotations

import shlex
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from app.services.audio import AudioError, AudioInfo, run

MP3_CBR_RATES = (32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320)


@dataclass(frozen=True)
class Preset:
    key: str
    label: str
    codec: str  # ffprobe codec name produced
    ext: str
    bitrate: int | None  # nominal kbps, None for lossless/custom
    lossless: bool = False


PRESETS: dict[str, Preset] = {
    "mp3_320": Preset("mp3_320", "MP3 320 kbps CBR", "mp3", "mp3", 320),
    "mp3_v0": Preset("mp3_v0", "MP3 V0 (VBR ~245 kbps)", "mp3", "mp3", 245),
    "aac_256": Preset("aac_256", "AAC 256 kbps (M4A)", "aac", "m4a", 256),
    "opus_160": Preset("opus_160", "Opus 160 kbps", "opus", "opus", 160),
    "flac": Preset("flac", "FLAC (lossless)", "flac", "flac", None, lossless=True),
    "keep": Preset("keep", "Keep original", "", "", None),
    "custom": Preset("custom", "Custom ffmpeg arguments", "", "", None),
}

SOURCE_EXT_FOR_CODEC = {
    "flac": "flac", "mp3": "mp3", "aac": "m4a", "alac": "m4a", "opus": "opus", "vorbis": "ogg",
    "wavpack": "wv", "ape": "ape",
}


@dataclass
class TranscodePlan:
    action: str  # "copy" | "transcode"
    ext: str
    args: list[str] = field(default_factory=list)
    bitrate: int | None = None
    note: str = ""


def _mp3_cbr_at_most(kbps: int) -> int:
    candidates = [r for r in MP3_CBR_RATES if r <= kbps]
    return candidates[-1] if candidates else MP3_CBR_RATES[0]


def source_ext(info: AudioInfo, current_ext: str) -> str:
    if info.codec.startswith("pcm_"):
        return current_ext or "wav"
    return SOURCE_EXT_FOR_CODEC.get(info.codec, current_ext or "bin")


def plan_transcode(
    info: AudioInfo,
    current_ext: str,
    preset_key: str,
    skip_if_matching: bool = True,
    custom_args: str = "",
    custom_ext: str = "mka",
) -> TranscodePlan:
    preset = PRESETS.get(preset_key, PRESETS["keep"])
    src_ext = source_ext(info, current_ext.lower().lstrip("."))
    src_br = info.bitrate

    if preset.key == "keep":
        return TranscodePlan("copy", src_ext, note="keep original")

    if preset.key == "custom":
        ext = (custom_ext or "mka").lstrip(".").lower()
        if skip_if_matching and ext == src_ext:
            return TranscodePlan("copy", src_ext, note="source already in the custom target format")
        return TranscodePlan("transcode", ext, shlex.split(custom_args), note="custom ffmpeg arguments")

    if preset.lossless:
        if not info.lossless:
            return TranscodePlan("copy", src_ext, note="lossy source kept as-is (no upward transcode to FLAC)")
        if info.codec == "flac" and skip_if_matching:
            return TranscodePlan("copy", "flac", note="source already FLAC")
        return TranscodePlan("transcode", "flac", ["-c:a", "flac", "-compression_level", "8"])

    target_br = preset.bitrate or 320
    if not info.lossless and src_br:
        same_codec = info.codec == preset.codec
        if same_codec and skip_if_matching and src_br <= target_br + 16:
            return TranscodePlan("copy", src_ext, bitrate=src_br, note="source already matches target")
        effective = min(target_br, src_br)
    else:
        effective = target_br

    if preset.codec == "mp3":
        if preset.key == "mp3_v0" and (info.lossless or not src_br or src_br >= 256):
            return TranscodePlan("transcode", "mp3", ["-c:a", "libmp3lame", "-q:a", "0"], bitrate=245)
        br = _mp3_cbr_at_most(effective)
        note = "" if br >= target_br else f"capped at source bitrate ({src_br} kbps)"
        return TranscodePlan("transcode", "mp3", ["-c:a", "libmp3lame", "-b:a", f"{br}k"], bitrate=br, note=note)
    if preset.codec == "aac":
        note = "" if effective >= target_br else f"capped at source bitrate ({src_br} kbps)"
        return TranscodePlan(
            "transcode", "m4a", ["-c:a", "aac", "-b:a", f"{effective}k", "-movflags", "+faststart"],
            bitrate=effective, note=note,
        )
    if preset.codec == "opus":
        note = "" if effective >= target_br else f"capped at source bitrate ({src_br} kbps)"
        return TranscodePlan(
            "transcode", "opus", ["-c:a", "libopus", "-b:a", f"{effective}k", "-vbr", "on"],
            bitrate=effective, note=note,
        )
    return TranscodePlan("copy", src_ext, note="unknown preset; kept original")


async def execute(plan: TranscodePlan, src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if plan.action == "copy":
        shutil.copy2(src, dest)
        return
    cmd = [
        "ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(src),
        "-map", "0:a:0", "-map_metadata", "-1", "-vn", *plan.args, str(dest),
    ]
    code, _out, err = await run(cmd, nice=True, timeout=1800, capture_stdout=False)
    if code != 0 or not dest.exists() or dest.stat().st_size == 0:
        dest.unlink(missing_ok=True)
        raise AudioError(f"ffmpeg transcode failed: {err.decode(errors='replace').strip()[:400]}")
