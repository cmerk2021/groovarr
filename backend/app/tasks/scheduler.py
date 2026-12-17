"""In-process scheduler with persisted state (tasks table) and no overlapping runs."""

from __future__ import annotations

import asyncio
import io
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from app.core.events import bus
from app.core.logging import get_logger, redact
from app.db.models import TaskState, utcnow
from app.db.session import session_scope

if TYPE_CHECKING:
    from app.core.context import AppContext

log = get_logger("scheduler")


class TaskLog:
    """Collects a run's log lines for the Tasks page."""

    def __init__(self, name: str) -> None:
        self.name = name
        self._buf = io.StringIO()
        self.logger = get_logger(f"task.{name}")

    def info(self, msg: str, *args: Any) -> None:
        text = msg % args if args else msg
        self._buf.write(f"{time.strftime('%H:%M:%S')} {text}\n")
        self.logger.info(text)

    def warning(self, msg: str, *args: Any) -> None:
        text = msg % args if args else msg
        self._buf.write(f"{time.strftime('%H:%M:%S')} WARNING {text}\n")
        self.logger.warning(text)

    def text(self) -> str:
        return redact(self._buf.getvalue())[-20000:]


TaskFunc = Callable[["AppContext", TaskLog], Awaitable[str | None]]


@dataclass(frozen=True)
class TaskDef:
    name: str
    title: str
    description: str
    default_interval: int  # seconds
    func: TaskFunc
    min_interval: int = 60
    manual_only: bool = False  # created disabled; only runs when triggered


class Scheduler:
    def __init__(self, ctx: AppContext, tasks: list[TaskDef]) -> None:
        self.ctx = ctx
        self.defs = {t.name: t for t in tasks}
        self.running: dict[str, float] = {}
        self._locks = {t.name: asyncio.Lock() for t in tasks}

    def ensure_rows(self) -> None:
        with session_scope() as db:
            for t in self.defs.values():
                row = db.get(TaskState, t.name)
                if row is None:
                    db.add(TaskState(name=t.name, enabled=not t.manual_only, interval_seconds=t.default_interval,
                                     next_run_at=utcnow() + timedelta(seconds=min(t.default_interval, 120))))

    def list(self) -> list[dict[str, Any]]:
        with session_scope() as db:
            rows = {r.name: r for r in db.scalars(select(TaskState)).all()}
        out = []
        for name, t in self.defs.items():
            r = rows.get(name)
            out.append({
                "name": name,
                "title": t.title,
                "description": t.description,
                "enabled": r.enabled if r else True,
                "interval_seconds": r.interval_seconds if r else t.default_interval,
                "min_interval": t.min_interval,
                "last_run_at": _iso(r.last_run_at) if r else None,
                "last_finished_at": _iso(r.last_finished_at) if r else None,
                "last_status": r.last_status if r else None,
                "last_duration": r.last_duration if r else None,
                "last_log": r.last_log if r else None,
                "next_run_at": _iso(r.next_run_at) if r else None,
                "running": name in self.running,
            })
        return out

    def update(self, name: str, enabled: bool | None, interval: int | None) -> None:
        t = self.defs[name]
        with session_scope() as db:
            row = db.get(TaskState, name)
            assert row is not None
            if enabled is not None:
                row.enabled = enabled
            if interval is not None:
                row.interval_seconds = max(t.min_interval, interval)
                row.next_run_at = (row.last_run_at or utcnow()) + timedelta(seconds=row.interval_seconds)
        bus.publish("task", {"name": name})

    def trigger(self, name: str) -> bool:
        """Run now (in the background). False if it is already running."""
        if name not in self.defs:
            raise KeyError(name)
        if self._locks[name].locked():
            return False
        self.ctx.spawn(self._run(name, manual=True), name=f"task-{name}")
        return True

    async def _run(self, name: str, manual: bool = False) -> None:
        lock = self._locks[name]
        if lock.locked():
            return
        async with lock:
            t = self.defs[name]
            tlog = TaskLog(name)
            started = time.monotonic()
            self.running[name] = time.time()
            with session_scope() as db:
                row = db.get(TaskState, name)
                assert row is not None
                row.last_run_at = utcnow()
                interval = row.interval_seconds
            bus.publish("task", {"name": name, "running": True})
            status = "ok"
            try:
                if manual:
                    tlog.info("started manually")
                summary = await t.func(self.ctx, tlog)
                if summary:
                    tlog.info(summary)
                if summary == "skipped":
                    status = "skipped"
            except asyncio.CancelledError:
                status = "error"
                tlog.warning("cancelled")
                raise
            except Exception as exc:  # noqa: BLE001
                status = "error"
                tlog.warning("failed: %s", exc)
                log.exception("task %s failed", name)
            finally:
                self.running.pop(name, None)
                with session_scope() as db:
                    row = db.get(TaskState, name)
                    if row is not None:
                        row.last_finished_at = utcnow()
                        row.last_status = status
                        row.last_duration = round(time.monotonic() - started, 2)
                        row.last_log = tlog.text()
                        row.next_run_at = utcnow() + timedelta(seconds=interval)
                bus.publish("task", {"name": name, "running": False, "status": status})

    async def run(self) -> None:
        self.ensure_rows()
        while True:
            try:
                now = utcnow()
                with session_scope() as db:
                    due = [r.name for r in db.scalars(select(TaskState)).all()
                           if r.enabled and r.name in self.defs and (r.next_run_at is None or r.next_run_at <= now)]
                for name in due:
                    if not self._locks[name].locked():
                        self.ctx.spawn(self._run(name), name=f"task-{name}")
            except asyncio.CancelledError:
                raise
            except Exception:  # pragma: no cover
                log.exception("scheduler loop error")
            await asyncio.sleep(5)


def _iso(dt: Any) -> str | None:
    return dt.isoformat() + "Z" if dt else None


logging.getLogger("groovarr.task").setLevel(logging.NOTSET)
