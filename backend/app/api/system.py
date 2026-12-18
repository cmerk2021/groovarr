"""Health, status, SSE events, logs, diagnostics, tasks and scans."""

from __future__ import annotations

import asyncio
import io
import json
import platform
import zipfile
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app import __version__
from app.api.deps import require_user
from app.core.config import SECRET_KEYS
from app.core.context import get_ctx
from app.core.events import bus
from app.core.logging import redact, ring
from app.db.models import Item, LibraryTrack, Request as RequestRow
from app.db.session import session_scope
from app.services.audio import ffmpeg_available, rsgain_available

public = APIRouter(tags=["system"])
router = APIRouter(tags=["system"], dependencies=[Depends(require_user)])


@public.get("/health")
async def health() -> dict[str, Any]:
    """Liveness probe used by the Docker HEALTHCHECK (no auth, no secrets)."""
    try:
        with session_scope() as db:
            db.execute(select(1))
        db_ok = True
    except Exception:  # noqa: BLE001
        db_ok = False
    if not db_ok:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "database unavailable")
    return {"status": "ok", "version": __version__}


@router.get("/status")
async def app_status() -> dict[str, Any]:
    ctx = get_ctx()
    with session_scope() as db:
        counts = dict(db.execute(select(Item.state, func.count()).group_by(Item.state)).all())
        library_total = db.scalar(select(func.count()).select_from(LibraryTrack)) or 0
    return {
        "version": __version__,
        "health": ctx.health.snapshot(),
        "engine": ctx.engine.status() if ctx.engine else None,
        "scans": ctx.scans.snapshot() if ctx.scans else None,
        "counts": counts,
        "library_total": library_total,
        "upgrade_error": ctx.upgrade_error,
        "tools": {"ffmpeg": ffmpeg_available(), "rsgain": rsgain_available()},
    }


@router.post("/status/recheck")
async def recheck() -> dict[str, Any]:
    ctx = get_ctx()
    ctx.health.force_recheck()
    ctx.health.check_disks()
    return {"ok": True}


@router.get("/events")
async def events(request: Request) -> StreamingResponse:
    """Server-Sent Events: item, request, health, task, scan and log notifications."""
    ctx = get_ctx()
    q = bus.subscribe()

    async def stream():  # type: ignore[no-untyped-def]
        try:
            hello = json.dumps({"type": "hello", "data": ctx.health.snapshot()}, default=str)
            yield f"retry: 3000\nevent: hello\ndata: {hello}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=15)
                    yield msg
                except TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            bus.unsubscribe(q)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/logs")
async def logs(
    level: str | None = Query(None, pattern="^(DEBUG|INFO|WARNING|ERROR|CRITICAL)$"),
    item_id: int | None = None,
    q: str | None = Query(None, max_length=200),
    limit: int = Query(500, ge=1, le=5000),
    after: int | None = None,
) -> dict[str, Any]:
    return {"logs": ring.query(level=level, item_id=item_id, search=q, limit=limit, after=after)}


@router.get("/diagnostics")
async def diagnostics() -> StreamingResponse:
    """A redacted zip bundle for bug reports: settings (no secrets), status, recent logs, recent items."""
    ctx = get_ctx()
    settings = ctx.settings.current.model_dump()
    for k in SECRET_KEYS:
        settings[k] = "***set***" if settings.get(k) else ""
    with session_scope() as db:
        counts = dict(db.execute(select(Item.state, func.count()).group_by(Item.state)).all())
        recent = db.scalars(select(Item).where(Item.state.in_(["failed", "unavailable", "awaiting_approval"]))
                            .order_by(Item.updated_at.desc()).limit(100)).all()
        recent_items = [
            {"id": i.id, "state": i.state, "title": i.title, "artists": i.artists, "album": i.album,
             "failed_stage": i.failed_stage, "error": i.error, "attempts": i.attempts}
            for i in recent
        ]
        n_requests = db.scalar(select(func.count()).select_from(RequestRow)) or 0
    status_doc = {
        "generated_at": datetime.now(UTC).isoformat(),
        "version": __version__,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "health": ctx.health.snapshot(),
        "engine": ctx.engine.status() if ctx.engine else None,
        "item_counts": counts,
        "requests": n_requests,
        "tools": {"ffmpeg": ffmpeg_available(), "rsgain": rsgain_available()},
        "tasks": ctx.scheduler.list() if ctx.scheduler else [],
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("settings.json", redact(json.dumps(settings, indent=2, default=str)))
        zf.writestr("status.json", redact(json.dumps(status_doc, indent=2, default=str)))
        zf.writestr("problem_items.json", redact(json.dumps(recent_items, indent=2, default=str)))
        zf.writestr("logs.jsonl", "\n".join(redact(json.dumps(r, default=str)) for r in ring.all()))
    buf.seek(0)
    name = f"groovarr-diagnostics-{datetime.now():%Y%m%d-%H%M%S}.zip"
    return StreamingResponse(buf, media_type="application/zip",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ------------------------------------------------------------------------- tasks/scans

@router.get("/tasks")
async def list_tasks() -> dict[str, Any]:
    ctx = get_ctx()
    assert ctx.scheduler is not None
    return {"tasks": ctx.scheduler.list()}


class TaskUpdate(BaseModel):
    enabled: bool | None = None
    interval_seconds: int | None = Field(default=None, ge=60, le=90 * 86400)


@router.patch("/tasks/{name}")
async def update_task(name: str, body: TaskUpdate) -> dict[str, Any]:
    ctx = get_ctx()
    assert ctx.scheduler is not None
    if name not in ctx.scheduler.defs:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown task")
    ctx.scheduler.update(name, body.enabled, body.interval_seconds)
    return {"tasks": ctx.scheduler.list()}


@router.post("/tasks/{name}/run")
async def run_task(name: str) -> dict[str, Any]:
    ctx = get_ctx()
    assert ctx.scheduler is not None
    if name not in ctx.scheduler.defs:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown task")
    started = ctx.scheduler.trigger(name)
    if not started:
        raise HTTPException(status.HTTP_409_CONFLICT, "task is already running")
    return {"ok": True}


@router.post("/scans/{service}")
async def scan(service: str) -> dict[str, Any]:
    ctx = get_ctx()
    if ctx.scans is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "scanner not running")
    if service == "navidrome":
        ok = await ctx.scans.scan_navidrome("manual")
    elif service == "slskd":
        ok = await ctx.scans.scan_slskd("manual")
    else:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown service")
    if not ok:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"{service} scan could not be started; see Logs")
    return {"ok": True}


class MockToggle(BaseModel):
    up: bool


@router.post("/mock/slskd")
async def mock_slskd(body: MockToggle) -> dict[str, Any]:
    """Demo/testing only (GROOVARR_MOCK_SERVICES=true): simulate slskd going down/up."""
    ctx = get_ctx()
    mock = ctx.mocks.get("slskd")
    if mock is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "mock services are not enabled")
    mock.up = body.up
    ctx.health.force_recheck()
    return {"ok": True, "up": body.up}
