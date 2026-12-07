"""ReplayGain via rsgain (track gain, written as tags)."""

from __future__ import annotations

from pathlib import Path

from app.services.audio import AudioError, rsgain_available, run


async def apply_replaygain(path: Path, target_lufs: float) -> None:
    if not rsgain_available():
        raise AudioError("rsgain is not installed")
    code, out, err = await run(
        ["rsgain", "custom", "--tagmode=i", f"--loudness={int(round(target_lufs))}", "--clip-mode=p", "-q", str(path)],
        nice=True, timeout=600,
    )
    if code != 0:
        msg = (err or out).decode(errors="replace").strip()
        raise AudioError(f"rsgain failed: {msg[:300]}")
