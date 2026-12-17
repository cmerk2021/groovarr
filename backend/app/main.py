"""Groovarr FastAPI application."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

from app import __version__
from app.api.router import api_router
from app.core.config import get_env
from app.core.context import AppContext, set_ctx
from app.core.logging import get_logger, setup_logging
from app.core.security import CSRF_HEADER, SecretBox
from app.db.migrate import upgrade_to_head
from app.db.session import init_engine, session_scope
from app.services import lyrics_upgrade
from app.services.settings_store import SettingsStore

log = get_logger("main")

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


class SecurityMiddleware(BaseHTTPMiddleware):
    """CSRF defence (custom header required on state-changing API calls) + security headers."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.url.path.startswith("/api/") and request.method not in SAFE_METHODS:
            # A custom header cannot be sent cross-site without a CORS preflight (which we never
            # allow), so together with the SameSite=Strict session cookie this blocks CSRF.
            if request.headers.get(CSRF_HEADER) != "1":
                return JSONResponse({"detail": "missing CSRF header"}, status_code=403)
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        if not request.url.path.startswith("/api/docs"):
            response.headers.setdefault(
                "Content-Security-Policy",
                "default-src 'self'; img-src 'self' data: https:; style-src 'self' 'unsafe-inline'; "
                "connect-src 'self'; frame-ancestors 'none'",
            )
        return response


def _prepare_dirs() -> None:
    env = get_env()
    for d in (env.config_dir, env.cache_dir, env.tmp_dir, env.logs_dir, env.backups_dir):
        d.mkdir(parents=True, exist_ok=True)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    env = get_env()
    setup_logging("INFO")
    _prepare_dirs()
    upgrade_to_head(env.db_path)
    init_engine(env.db_path)
    box = SecretBox(env.key_path)
    store = SettingsStore(box)
    with session_scope() as db:
        settings = store.load(db)
    setup_logging(settings.log_level)
    ctx = AppContext(env, box, store)
    set_ctx(ctx)
    log.info("Groovarr %s starting (mock services: %s)", __version__, env.mock_services)

    from app.tasks.definitions import TASKS
    from app.tasks.scheduler import Scheduler
    from app.workers.engine import QueueEngine
    from app.workers.scans import ScanDebouncer

    ctx.engine = QueueEngine(ctx)
    ctx.scans = ScanDebouncer(ctx)
    ctx.scheduler = Scheduler(ctx, TASKS)
    ctx.scheduler.ensure_rows()
    lyrics_upgrade.init_state()
    ctx.health.check_disks()
    loops: list[asyncio.Task[None]] = []
    if not env.disable_workers:
        loops = [
            asyncio.create_task(ctx.health.run(), name="health"),
            asyncio.create_task(ctx.engine.run(), name="engine"),
            asyncio.create_task(ctx.scans.run(), name="scans"),
            asyncio.create_task(ctx.scheduler.run(), name="scheduler"),
        ]
    try:
        yield
    finally:
        for t in loops:
            t.cancel()
        await asyncio.gather(*loops, return_exceptions=True)
        await ctx.aclose()
        set_ctx(None)
        log.info("Groovarr stopped")


def create_app() -> FastAPI:
    env = get_env()
    app = FastAPI(
        title="Groovarr",
        version=__version__,
        description="Soulseek (slskd) to Navidrome music acquisition and library manager",
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.add_middleware(SecurityMiddleware)
    app.include_router(api_router)

    static_dir: Path = env.static_dir
    index = static_dir / "index.html"
    if (static_dir / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=static_dir / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa(full_path: str) -> Response:
        if full_path.startswith("api/"):
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        candidate = (static_dir / full_path).resolve()
        if full_path and candidate.is_file() and static_dir.resolve() in candidate.parents:
            return FileResponse(candidate)
        if index.is_file():
            return FileResponse(index, headers={"Cache-Control": "no-cache"})
        return JSONResponse({"detail": "frontend not built; API is available under /api"}, status_code=404)

    return app


app = create_app()
