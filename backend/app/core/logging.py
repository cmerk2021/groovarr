"""Structured JSON logging to stdout plus an in-memory ring buffer for the Logs page."""

from __future__ import annotations

import collections
import json
import logging
import re
import threading
from datetime import UTC, datetime
from typing import Any

_RING_SIZE = 5000

# Anything that looks like a credential gets scrubbed before it is written anywhere.
_REDACT_PATTERNS = [
    re.compile(r"(?i)(bearer\s+)([A-Za-z0-9._\-]+)"),
    re.compile(r"(?i)(api[_-]?key|password|secret|token|authorization|x-api-key)([\"']?\s*[:=]\s*[\"']?)([^\s\"'&,}]+)"),
    re.compile(r"(?i)([?&](?:t|s|p|token|apikey)=)([^&\s]+)"),
]


def redact(text: str) -> str:
    for pat in _REDACT_PATTERNS:
        if pat.groups == 3:
            text = pat.sub(lambda m: f"{m.group(1)}{m.group(2)}***", text)
        else:
            text = pat.sub(lambda m: f"{m.group(1)}***", text)
    return text


class RingBuffer:
    def __init__(self, size: int = _RING_SIZE) -> None:
        self._buf: collections.deque[dict[str, Any]] = collections.deque(maxlen=size)
        self._lock = threading.Lock()
        self._seq = 0

    def append(self, record: dict[str, Any]) -> None:
        with self._lock:
            self._seq += 1
            record["seq"] = self._seq
            self._buf.append(record)

    def query(
        self,
        level: str | None = None,
        item_id: int | None = None,
        search: str | None = None,
        limit: int = 500,
        after: int | None = None,
    ) -> list[dict[str, Any]]:
        min_level = logging.getLevelName(level.upper()) if level else 0
        if not isinstance(min_level, int):
            min_level = 0
        with self._lock:
            items = list(self._buf)
        out = []
        needle = search.lower() if search else None
        for rec in reversed(items):
            if after is not None and rec["seq"] <= after:
                break
            if rec["levelno"] < min_level:
                continue
            if item_id is not None and rec.get("item_id") != item_id:
                continue
            if needle and needle not in rec["message"].lower() and needle not in rec["logger"].lower():
                continue
            out.append(rec)
            if len(out) >= limit:
                break
        return out

    def all(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._buf)


ring = RingBuffer()

_RESERVED = set(vars(logging.makeLogRecord({})).keys()) | {"message", "asctime"}


def _record_to_dict(record: logging.LogRecord) -> dict[str, Any]:
    msg = redact(record.getMessage())
    data: dict[str, Any] = {
        "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
        "level": record.levelname,
        "levelno": record.levelno,
        "logger": record.name,
        "message": msg,
    }
    for key, value in record.__dict__.items():
        if key in _RESERVED or key.startswith("_"):
            continue
        if isinstance(value, (str, int, float, bool)) or value is None:
            data[key] = redact(value) if isinstance(value, str) else value
    if record.exc_info:
        data["exc"] = redact(logging.Formatter().formatException(record.exc_info))
    return data


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        data = _record_to_dict(record)
        data.pop("levelno", None)
        return json.dumps(data, default=str)


class RingHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        try:
            ring.append(_record_to_dict(record))
        except Exception:  # pragma: no cover - logging must never raise
            pass


_configured = False


def setup_logging(level: str = "INFO") -> None:
    global _configured
    root = logging.getLogger()
    if not _configured:
        root.handlers.clear()
        stream = logging.StreamHandler()
        stream.setFormatter(JsonFormatter())
        root.addHandler(stream)
        root.addHandler(RingHandler())
        for noisy in ("httpx", "httpcore", "uvicorn.access", "aiosqlite", "multipart"):
            logging.getLogger(noisy).setLevel(logging.WARNING)
        _configured = True
    set_level(level)


def set_level(level: str) -> None:
    lvl = logging.getLevelName(level.upper())
    if not isinstance(lvl, int):
        lvl = logging.INFO
    logging.getLogger().setLevel(lvl)
    logging.getLogger("groovarr").setLevel(lvl)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(f"groovarr.{name}")
