"""Tiny helpers over the ``app_meta`` key/value table (version, schema, backup and discover state)."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import AppMeta, utcnow


def get_meta(db: Session, key: str, default: str | None = None) -> str | None:
    row = db.get(AppMeta, key)
    return row.value if row is not None else default


def set_meta(db: Session, key: str, value: str) -> None:
    row = db.get(AppMeta, key)
    if row is None:
        db.add(AppMeta(key=key, value=value))
    else:
        row.value = value
        row.updated_at = utcnow()
    db.flush()


def get_json(db: Session, key: str, default: Any = None) -> Any:
    raw = get_meta(db, key)
    if raw is None:
        return default
    try:
        return json.loads(raw)
    except ValueError:
        return default


def set_json(db: Session, key: str, value: Any) -> None:
    set_meta(db, key, json.dumps(value, default=str))
