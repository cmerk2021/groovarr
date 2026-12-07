"""ffprobe/ffmpeg helpers: probing, decode validation, and fake-lossless detection."""

from __future__ import annotations

import asyncio
import json
import shutil
from dataclasses import dataclass
from pathlib import Path

from app.core.logging import get_logger

log = get_logger("audio")

LOSSLESS_CODECS = frozenset({"flac", "alac", "wavpack", "ape", "tta", "mlp", "truehd"})


def is_lossless_codec(codec: str) -> bool:
    return codec in LOSSLESS_CODECS or codec.startswith("pcm_")


@dataclass
class AudioInfo:
    codec: str
    format_name: str
    duration: float
    bitrate: int | None  # kbps
    sample_rate: int | None
    channels: int | None
    bits: int | None

    @property
    def lossless(self) -> bool:
        return is_lossless_codec(self.codec)


class AudioError(Exception):
    pass


async def run(cmd: list[str], *, nice: bool = False, timeout: float = 1800, stdin_bytes: bytes | None = None,
              capture_stdout: bool = True) -> tuple[int, bytes, bytes]:
    if nice and shutil.which("nice"):
        cmd = ["nice", "-n", "10", *cmd]
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE if capture_stdout else asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        raise AudioError(f"{Path(cmd[0]).name} timed out after {timeout:.0f}s") from None
    return proc.returncode or 0, out or b"", err or b""


async def probe(path: Path) -> AudioInfo:
    code, out, err = await run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams",
         "-select_streams", "a:0", str(path)],
        timeout=120,
    )
    if code != 0:
        raise AudioError(f"ffprobe failed: {err.decode(errors='replace').strip()[:300]}")
    data = json.loads(out or b"{}")
    streams = data.get("streams") or []
    if not streams:
        raise AudioError("no audio stream found")
    st = streams[0]
    fmt = data.get("format") or {}
    duration = float(st.get("duration") or fmt.get("duration") or 0)
    br_raw = st.get("bit_rate") or fmt.get("bit_rate")
    bits = st.get("bits_per_raw_sample") or st.get("bits_per_sample")
    return AudioInfo(
        codec=(st.get("codec_name") or "").lower(),
        format_name=(fmt.get("format_name") or "").lower(),
        duration=duration,
        bitrate=int(int(br_raw) / 1000) if br_raw else None,
        sample_rate=int(st["sample_rate"]) if st.get("sample_rate") else None,
        channels=st.get("channels"),
        bits=int(bits) if bits and str(bits).isdigit() and int(bits) > 0 else None,
    )


async def decode_check(path: Path) -> None:
    """Fully decode the file; raise if ffmpeg reports errors."""
    code, _out, err = await run(
        ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", str(path), "-map", "0:a:0", "-f", "null", "-"],
        nice=True, timeout=900, capture_stdout=False,
    )
    msg = err.decode(errors="replace").strip()
    if code != 0:
        raise AudioError(f"decode failed: {msg[:300] or 'ffmpeg exit ' + str(code)}")


def find_cliff(freqs: list[float] | object, levels_db: object, sample_rate: int) -> float | None:
    """Locate a brick-wall lowpass typical of lossy encoders.

    Returns the cutoff frequency in Hz if the smoothed spectrum drops by >= 25 dB within
    ~1 kHz and stays near the floor above it; ``None`` when no such cliff exists.
    """
    import numpy as np

    f = np.asarray(freqs)
    lv = np.asarray(levels_db)
    nyq = sample_rate / 2
    ref_band = (f > 1000) & (f < 8000)
    if not ref_band.any():
        return None
    ref = float(np.median(lv[ref_band]))
    best_drop, best_f = 0.0, None
    for cut in np.arange(12000, nyq - 600, 100.0):
        below = lv[(f >= cut - 1000) & (f < cut - 150)]
        above = lv[(f > cut + 150) & (f <= min(nyq, cut + 1000))]
        if len(below) == 0 or len(above) == 0:
            continue
        drop = float(below.mean() - above.mean())
        rest = lv[f > cut + 150]
        if drop > best_drop and float(rest.mean()) < ref - 45:
            best_drop, best_f = drop, float(cut)
    if best_f is not None and best_drop >= 25:
        return best_f
    return None


async def spectral_cutoff(path: Path, duration: float, sample_rate: int | None) -> float | None:
    """Estimate a lossy-style frequency cutoff from 30 s of audio in the middle of the track."""
    try:
        import numpy as np
    except ImportError:  # pragma: no cover
        return None
    sr = sample_rate or 44100
    start = max(0.0, duration / 2 - 15)
    code, out, _err = await run(
        ["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{start:.2f}", "-t", "30", "-i", str(path),
         "-map", "0:a:0", "-ac", "1", "-f", "f32le", "-acodec", "pcm_f32le", "-"],
        nice=True, timeout=300,
    )
    if code != 0 or len(out) < 4 * 8192:
        return None
    samples = np.frombuffer(out, dtype=np.float32)
    n = 8192
    frames = len(samples) // n
    if frames < 2:
        return None
    win = np.hanning(n).astype(np.float32)
    spec = np.zeros(n // 2 + 1, dtype=np.float64)
    used = 0
    for i in range(frames):
        chunk = samples[i * n:(i + 1) * n]
        if float(np.abs(chunk).max()) < 1e-4:
            continue  # skip silence
        spec += np.abs(np.fft.rfft(chunk * win)) ** 2
        used += 1
    if used == 0:
        return None
    spec /= used
    levels = 10 * np.log10(spec + 1e-20)
    kernel = np.ones(9) / 9
    levels = np.convolve(levels, kernel, mode="same")
    freqs = np.fft.rfftfreq(n, d=1.0 / sr)
    return find_cliff(freqs, levels, sr)


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


def rsgain_available() -> bool:
    return shutil.which("rsgain") is not None
