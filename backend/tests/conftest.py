from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


@pytest.fixture
def tmp_env(tmp_path, monkeypatch):
    """Point every Groovarr path at a temp dir and enable mock services."""
    for name in ("config", "music", "downloads", "originals"):
        (tmp_path / name).mkdir()
    monkeypatch.setenv("GROOVARR_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("GROOVARR_MUSIC_DIR", str(tmp_path / "music"))
    monkeypatch.setenv("GROOVARR_DOWNLOADS_DIR", str(tmp_path / "downloads"))
    monkeypatch.setenv("GROOVARR_ORIGINALS_DIR", str(tmp_path / "originals"))
    monkeypatch.setenv("GROOVARR_STATIC_DIR", str(tmp_path / "static"))
    monkeypatch.setenv("GROOVARR_MOCK_SERVICES", "true")
    from app.core import config

    config.reset_env()
    yield tmp_path
    config.reset_env()
    os.environ.pop("GROOVARR_MOCK_SERVICES", None)
