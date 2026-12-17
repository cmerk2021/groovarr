from datetime import datetime, timedelta

import numpy as np

from app.core.logging import redact
from app.core.security import LoginRateLimiter, SecretBox, hash_password, verify_password
from app.services.audio import find_cliff
from app.services.library import next_lyrics_check


def _spectrum(cutoff_hz: float | None, sr: int = 44100):
    freqs = np.linspace(0, sr / 2, 4097)
    levels = -30 - 20 * (freqs / (sr / 2))  # gentle natural roll-off
    if cutoff_hz is not None:
        levels = np.where(freqs > cutoff_hz, -140.0, levels)
    return freqs, levels


def test_cliff_detected_for_lossy_lowpass():
    f, lv = _spectrum(16000)
    cut = find_cliff(f, lv, 44100)
    assert cut is not None and 15000 <= cut <= 17000


def test_no_cliff_for_full_band_audio():
    f, lv = _spectrum(None)
    assert find_cliff(f, lv, 44100) is None


def test_lyrics_schedule_daily_weekly_monthly_never_gives_up():
    added = datetime(2026, 1, 1)
    assert next_lyrics_check(added, "missing", now=added + timedelta(days=3)) == added + timedelta(days=4)
    assert next_lyrics_check(added, "plain", now=added + timedelta(days=20)) == added + timedelta(days=27)
    later = added + timedelta(days=400)
    assert next_lyrics_check(added, "missing", now=later) == later + timedelta(days=30)
    assert next_lyrics_check(added, "synced") is None
    assert next_lyrics_check(added, "enhanced") is None


def test_secret_box_roundtrip_and_key_file_mode(tmp_path):
    box = SecretBox(tmp_path / "secret.key")
    token = box.encrypt("hunter2")
    assert token != "hunter2" and box.decrypt(token) == "hunter2"
    assert (tmp_path / "secret.key").stat().st_mode & 0o777 == 0o600
    assert SecretBox(tmp_path / "secret.key").decrypt(token) == "hunter2"  # key persisted
    assert box.decrypt("garbage") == ""


def test_password_hashing():
    h = hash_password("correct horse")
    assert h.startswith("$argon2")
    assert verify_password(h, "correct horse") and not verify_password(h, "wrong")


def test_login_limiter_window():
    lim = LoginRateLimiter(max_failures=2, window=60)
    lim.record_failure("ip", now=0)
    lim.record_failure("ip", now=1)
    assert lim.retry_after("ip", now=2) > 0
    assert lim.retry_after("ip", now=62) == 0


def test_redaction():
    assert "hunter2" not in redact("password=hunter2")
    assert "abc.def" not in redact("Authorization: Bearer abc.def")
    assert "s3cr3t" not in redact('{"api_key": "s3cr3t"}')
    assert "tok" not in redact("GET /rest/ping.view?u=me&t=tok&s=salt")
