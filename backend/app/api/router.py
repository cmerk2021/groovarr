from __future__ import annotations

from fastapi import APIRouter

from app.api import auth, dashboard, files, library, lyrics, queue, settings, spotify, system

api_router = APIRouter(prefix="/api")
api_router.include_router(system.public)
api_router.include_router(auth.router)
api_router.include_router(settings.router)
api_router.include_router(spotify.router)
api_router.include_router(queue.router)
api_router.include_router(library.router)
api_router.include_router(files.router)
api_router.include_router(lyrics.router)
api_router.include_router(system.router)
api_router.include_router(dashboard.router)
