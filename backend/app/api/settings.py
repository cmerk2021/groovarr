"""Settings, connection tests, presets and the setup wizard."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ValidationError

from app.api.deps import require_user
from app.core.config import PRESETS, AppSettings
from app.core.context import get_ctx
from app.db.session import session_scope
from app.services.errors import AuthError, ServiceError
from app.services.transcode import PRESETS as FORMAT_PRESETS
from app.utils.paths import KNOWN_TOKENS, TrackMeta, build_relative_path, validate_pattern

router = APIRouter(tags=["settings"], dependencies=[Depends(require_user)])

SHARING_NOTE = (
    "Soulseek works best when everyone shares. Sharing your music folder from slskd (in slskd's own "
    "settings, under 'shares' → 'directories') makes other users far more likely to let you download. "
    "Groovarr never changes slskd's configuration or shares for you."
)

SAMPLE_META = TrackMeta(
    title="Song Title", artists=["Main Artist", "Featured Artist"], album="Album Name", album_artist="Main Artist",
    track_number=3, disc_number=1, total_discs=2, total_tracks=12, release_date="2021-05-14",
)


def _payload() -> dict[str, Any]:
    ctx = get_ctx()
    return {
        "settings": ctx.settings.current.public_dict(),
        "defaults": AppSettings().public_dict(),
        "presets": PRESETS,
        "formats": [{"key": p.key, "label": p.label} for p in FORMAT_PRESETS.values()],
        "tokens": sorted(KNOWN_TOKENS),
        "sharing_note": SHARING_NOTE,
        "mock": ctx.env.mock_services,
        "paths": {
            "music": str(ctx.env.music_dir),
            "downloads": str(ctx.env.downloads_dir),
            "originals": str(ctx.env.originals_dir),
            "originals_mounted": ctx.env.originals_dir.is_dir(),
        },
    }


@router.get("/settings")
async def get_settings() -> dict[str, Any]:
    return _payload()


@router.put("/settings")
async def put_settings(changes: dict[str, Any]) -> dict[str, Any]:
    ctx = get_ctx()
    for key in ("folder_pattern", "playlist_pattern"):
        if key in changes:
            try:
                validate_pattern(str(changes[key]))
            except ValueError as exc:
                raise HTTPException(422, f"{key}: {exc}") from exc
    if changes.get("library_format") == "custom" and not str(
        changes.get("custom_ffmpeg_args", ctx.settings.current.custom_ffmpeg_args)
    ).strip():
        raise HTTPException(422, "custom format needs ffmpeg arguments")
    changes.pop("setup_complete", None)
    try:
        with session_scope() as db:
            ctx.settings.update(db, changes)
    except ValidationError as exc:
        errs = "; ".join(f"{'.'.join(str(x) for x in e['loc'])}: {e['msg']}" for e in exc.errors())
        raise HTTPException(422, errs) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return _payload()


@router.post("/settings/preset/{name}")
async def apply_preset(name: str) -> dict[str, Any]:
    if name not in PRESETS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown preset")
    ctx = get_ctx()
    with session_scope() as db:
        ctx.settings.update(db, PRESETS[name])
    return _payload()


class PatternPreview(BaseModel):
    pattern: str


@router.post("/settings/preview-pattern")
async def preview_pattern(body: PatternPreview) -> dict[str, Any]:
    try:
        validate_pattern(body.pattern)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    single = TrackMeta(**{**SAMPLE_META.__dict__, "total_discs": 1})
    return {
        "ok": True,
        "examples": [
            build_relative_path(body.pattern, single, "flac"),
            build_relative_path(body.pattern, SAMPLE_META, "flac"),
        ],
    }


class TestRequest(BaseModel):
    overrides: dict[str, Any] = {}


@router.post("/settings/test/{service}")
async def test_connection(service: str, body: TestRequest) -> dict[str, Any]:
    """Live connection test using saved settings plus unsaved form values."""
    if service not in ("slskd", "navidrome", "spotify"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown service")
    ctx = get_ctx()
    client = ctx.test_client(service, body.overrides)
    owned = client is not getattr(ctx, "spotify_api" if service == "spotify" else service) and not ctx.env.mock_services
    try:
        details = await client.check()
        result: dict[str, Any] = {"ok": True, "message": "Connected", "details": details}
        if service == "slskd":
            remote = await client.downloads_dir()
            mapping = body.overrides.get("slskd_download_path") or ctx.settings.current.slskd_download_path
            if remote:
                result["details"]["downloads_dir"] = remote
                if remote.rstrip("/") != str(ctx.env.downloads_dir) and not mapping:
                    result["warning"] = (
                        f"slskd saves downloads to '{remote}', which differs from Groovarr's "
                        f"'{ctx.env.downloads_dir}'. That's fine if it is the same folder mounted at a different "
                        "path. If downloads are not found, set the path mapping to "
                        f"'{remote}'."
                    )
        if service == "navidrome":
            result["message"] = f"Connected to Navidrome {details.get('version') or ''}".strip()
        if service == "spotify":
            result["message"] = "Spotify credentials accepted"
        ctx.health.report_ok(service)
        return result
    except AuthError as exc:
        return {"ok": False, "message": exc.message, "kind": "auth"}
    except ServiceError as exc:
        return {"ok": False, "message": exc.message, "kind": "connection"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": f"{exc.__class__.__name__}: {exc}", "kind": "unknown"}
    finally:
        if owned:
            await client.aclose()


@router.post("/setup/complete")
async def complete_setup() -> dict[str, Any]:
    ctx = get_ctx()
    with session_scope() as db:
        ctx.settings.update(db, {"setup_complete": True})
    ctx.health.force_recheck()
    ctx.wake_workers()
    return _payload()
