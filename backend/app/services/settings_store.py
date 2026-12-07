"""DB-backed settings with secrets encrypted at rest.

On first run (empty settings table) values from the environment seed the DB.
Afterwards the DB is the source of truth. The current settings are cached in
memory; listeners are notified on every change so limiters etc. can reconfigure.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import SECRET_KEYS, AppSettings, seed_from_env
from app.core.logging import get_logger
from app.core.security import SecretBox
from app.db.models import Setting

log = get_logger("settings")

Listener = Callable[[AppSettings, AppSettings], None]


class SettingsStore:
    def __init__(self, box: SecretBox) -> None:
        self.box = box
        self._current = AppSettings()
        self._listeners: list[Listener] = []

    @property
    def current(self) -> AppSettings:
        return self._current

    def on_change(self, listener: Listener) -> None:
        self._listeners.append(listener)

    def load(self, session: Session) -> AppSettings:
        rows = session.scalars(select(Setting)).all()
        if not rows:
            seeded = seed_from_env()
            if seeded:
                log.info("seeding settings from environment", extra={"keys": ",".join(sorted(seeded))})
            self._write(session, seeded)
            rows = session.scalars(select(Setting)).all()
        data: dict[str, Any] = {}
        for row in rows:
            if row.key not in AppSettings.model_fields:
                continue
            try:
                if row.is_secret:
                    data[row.key] = self.box.decrypt(row.value)
                else:
                    data[row.key] = json.loads(row.value)
            except (ValueError, TypeError):
                log.warning("ignoring unreadable setting", extra={"key": row.key})
        try:
            self._current = AppSettings(**data)
        except ValidationError as exc:
            log.error("stored settings invalid, falling back per-field: %s", exc.error_count())
            merged = AppSettings().model_dump()
            for key, value in data.items():
                try:
                    AppSettings(**{**merged, key: value})
                    merged[key] = value
                except ValidationError:
                    continue
            self._current = AppSettings(**merged)
        return self._current

    def _write(self, session: Session, values: dict[str, Any]) -> None:
        for key, value in values.items():
            secret = key in SECRET_KEYS
            stored = self.box.encrypt(str(value)) if secret else json.dumps(value)
            row = session.get(Setting, key)
            if row is None:
                session.add(Setting(key=key, value=stored, is_secret=secret))
            else:
                row.value = stored
                row.is_secret = secret
        session.flush()

    def update(self, session: Session, changes: dict[str, Any]) -> AppSettings:
        """Validate and persist a partial update.

        Secret fields sent as ``None`` or ``""`` are left unchanged (the API never returns
        them, so forms post them back empty); send ``<key>_clear: true`` to erase one.
        """
        clean: dict[str, Any] = {}
        for key in SECRET_KEYS:
            if changes.get(f"{key}_clear") is True:
                clean[key] = ""
        for key, value in changes.items():
            if key not in AppSettings.model_fields:
                continue
            if key in SECRET_KEYS and (value is None or value == ""):
                continue
            clean[key] = value
        new = AppSettings(**{**self._current.model_dump(), **clean})  # raises ValidationError
        if new.floor_threshold > new.auto_threshold:
            raise ValueError("floor threshold must not exceed the auto-download threshold")
        self._write(session, {k: getattr(new, k) for k in clean})
        old, self._current = self._current, new
        for listener in self._listeners:
            try:
                listener(old, new)
            except Exception:  # pragma: no cover
                log.exception("settings listener failed")
        changed = sorted(k for k in clean if getattr(old, k) != getattr(new, k))
        if changed:
            log.info("settings updated", extra={"keys": ",".join(changed)})
        return new
