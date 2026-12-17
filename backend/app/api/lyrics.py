"""Word-synced lyrics upgrade: prompt state, start and dismiss."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.deps import require_user
from app.core.context import get_ctx
from app.services import lyrics_upgrade

router = APIRouter(prefix="/lyrics", tags=["lyrics"], dependencies=[Depends(require_user)])


def _payload() -> dict[str, Any]:
    ctx = get_ctx()
    running = bool(ctx.scheduler and lyrics_upgrade.TASK in ctx.scheduler.running)
    data = lyrics_upgrade.status()
    if running:
        data["state"] = "running"
    data["blocked"] = lyrics_upgrade.start_error(ctx)
    return data


@router.get("/upgrade")
async def get_upgrade() -> dict[str, Any]:
    return _payload()


@router.post("/upgrade/start")
async def start_upgrade() -> dict[str, Any]:
    ctx = get_ctx()
    assert ctx.scheduler is not None
    if (why := lyrics_upgrade.start_error(ctx)) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, why)
    if not ctx.scheduler.trigger(lyrics_upgrade.TASK):
        raise HTTPException(status.HTTP_409_CONFLICT, "the lyrics scan is already running")
    return _payload() | {"state": "running"}


@router.post("/upgrade/dismiss")
async def dismiss_upgrade() -> dict[str, Any]:
    lyrics_upgrade.dismiss()
    return _payload()
