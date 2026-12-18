"""Dashboard, Discover and About endpoints (v2, additive)."""

from __future__ import annotations

import sys
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select

from app import SCHEMA_VERSION, __version__
from app.api.deps import require_user
from app.core.context import get_ctx
from app.db.models import AppMeta
from app.db.session import session_scope
from app.services import discover
from app.services.audio import ffmpeg_available, rsgain_available

router = APIRouter(tags=["v2"], dependencies=[Depends(require_user)])


@router.get("/dashboard")
async def dashboard() -> dict[str, Any]:
    ctx = get_ctx()
    return ctx.dashboard.get() if ctx.dashboard is not None else {}


def _need_v2_schema() -> None:
    if get_ctx().upgrade_error is not None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Discover is unavailable: the v2 database upgrade failed")


@router.get("/discover")
async def list_discover(
    kind: Literal["all", "artist", "album"] = "all",
    q: str | None = Query(None, max_length=100),
    limit: int = Query(60, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    ctx = get_ctx()
    s = ctx.settings.current
    if ctx.upgrade_error is not None:
        return {"enabled": False, "items": [], "total": 0, "building": False, "progress": None,
                "last_run": None, "dismissed_count": 0}
    running = bool(ctx.scheduler and "discover_refresh" in ctx.scheduler.running)
    with session_scope() as db:
        st = discover.status(db, enabled=s.discover_enabled, running=running)
        recs, total = ([], 0)
        if s.discover_enabled:
            recs, total = discover.visible_recommendations(db, kind=kind, q=q, limit=limit, offset=offset)
        return {
            "enabled": st["enabled"], "items": [discover.rec_dict(r) for r in recs], "total": total,
            "building": st["building"], "progress": st["progress"], "last_run": st["last_run"],
            "dismissed_count": discover.dismissal_count(db),
        }


@router.post("/discover/dismissals/reset")
async def reset_dismissals() -> dict[str, Any]:
    _need_v2_schema()
    with session_scope() as db:
        n = discover.reset_dismissals(db)
    return {"ok": True, "reset": n}


@router.post("/discover/refresh")
async def refresh_discover() -> dict[str, Any]:
    _need_v2_schema()
    ctx = get_ctx()
    assert ctx.scheduler is not None
    if not ctx.scheduler.trigger("discover_refresh"):
        raise HTTPException(status.HTTP_409_CONFLICT, "Discover is already refreshing")
    return {"ok": True}


@router.post("/discover/{rec_id}/dismiss")
async def dismiss_rec(rec_id: int) -> dict[str, Any]:
    _need_v2_schema()
    with session_scope() as db:
        if not discover.dismiss(db, rec_id):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown recommendation")
    return {"ok": True}


@router.get("/about")
async def about() -> dict[str, Any]:
    ctx = get_ctx()
    info: dict[str, Any] = {
        "app_version": __version__, "schema_version": SCHEMA_VERSION, "schema_revision": None,
        "first_v2_start": None, "previous_version": None,
        "backup": {"path": None, "created_at": None}, "upgrade_error": ctx.upgrade_error,
        "python": sys.version.split()[0], "tools": {"ffmpeg": ffmpeg_available(), "rsgain": rsgain_available()},
    }
    from app.db.migrate import current_revision

    info["schema_revision"] = current_revision(ctx.env.db_path)
    if ctx.upgrade_error is not None:
        info["schema_version"] = 1
    if ctx.upgrade_error is None:
        with session_scope() as db:
            m = {r.key: r.value for r in db.scalars(select(AppMeta))}
        info["app_version"] = __version__
        info["first_v2_start"] = m.get("first_v2_start") or None
        info["previous_version"] = m.get("previous_version") or None
        info["backup"] = {"path": m.get("upgrade_backup") or None, "created_at": m.get("upgrade_backup_at") or None}
        try:
            info["schema_version"] = int(m.get("schema_version", SCHEMA_VERSION))
        except ValueError:
            pass
    return info
