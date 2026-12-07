"""File browser API for the music library (/api/files)."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from app.api.deps import require_user
from app.core.context import get_ctx
from app.core.logging import get_logger
from app.db.session import session_scope
from app.services import files as fs
from app.services.audio import AudioError, ffmpeg_available, probe

log = get_logger("files")
router = APIRouter(prefix="/files", tags=["files"], dependencies=[Depends(require_user)])

PathQ = Query("", max_length=4096)


def _http(exc: fs.FileBrowserError) -> HTTPException:
    return HTTPException(exc.status, exc.message)


def _root():  # type: ignore[no-untyped-def]
    return get_ctx().env.music_dir


@router.get("/list")
async def list_dir(path: str = PathQ) -> dict[str, Any]:
    root = _root()
    snap = await fs.usage_cache.get(root)
    with session_scope() as db:
        folders = fs.playlist_folders(db)
    try:
        entries = await asyncio.to_thread(fs.list_dir, root, path, snap, folders)
        if any(e["type"] == "dir" and e["size"] is None for e in entries):
            # a folder appeared since the last size scan; rescan so sizes stay accurate
            snap = await fs.usage_cache.get(root, refresh=True)
            entries = await asyncio.to_thread(fs.list_dir, root, path, snap, folders)
    except fs.FileBrowserError as exc:
        raise _http(exc) from exc
    audio = [e["path"] for e in entries if e["kind"] == "audio"]
    with session_scope() as db:
        refs = fs.library_refs(db, audio)
    for e in entries:
        e["library"] = refs.get(e["path"]) if e["kind"] == "audio" else None
    return {"path": fs.normalize_rel(path), "entries": entries}


@router.get("/usage")
async def usage(path: str = PathQ, refresh: bool = False) -> dict[str, Any]:
    root = _root()
    try:
        _, rel = fs.resolve(root, path)
    except fs.FileBrowserError as exc:
        raise _http(exc) from exc
    snap = await fs.usage_cache.get(root, refresh=refresh)
    with session_scope() as db:
        folders = fs.playlist_folders(db)
    here = snap.dirs.get(rel, [0, 0])
    return {
        "path": rel,
        "disk": await asyncio.to_thread(fs.disk_info, root),
        "library": {"bytes": snap.total_bytes, "files": snap.total_files},
        "folder": {"bytes": here[0], "files": here[1]},
        "children": fs.usage_children(snap, rel, folders),
        "scanned_at": snap.scanned_at,
        "scan_seconds": snap.duration,
    }


@router.get("/text")
async def text(path: str = PathQ) -> dict[str, Any]:
    try:
        return await asyncio.to_thread(fs.read_text, _root(), path)
    except fs.FileBrowserError as exc:
        raise _http(exc) from exc


@router.get("/raw")
async def raw(path: str = PathQ) -> FileResponse:
    """Serve an image file (cover.jpg etc.). Other file types are refused."""
    try:
        p, mime = fs.image_path(_root(), path)
    except fs.FileBrowserError as exc:
        raise _http(exc) from exc
    return FileResponse(p, media_type=mime, headers={"Cache-Control": "private, max-age=60"})


@router.get("/embedded-cover")
async def embedded_cover(path: str = PathQ) -> Response:
    try:
        p, _ = fs.resolve(_root(), path)
    except fs.FileBrowserError as exc:
        raise _http(exc) from exc
    if not p.is_file() or fs.file_kind(p.name) != "audio":
        raise HTTPException(404, "audio file not found")
    found = await asyncio.to_thread(fs.embedded_cover, p)
    if found is None:
        raise HTTPException(404, "no embedded cover")
    data, mime = found
    return Response(data, media_type=mime, headers={"Cache-Control": "private, max-age=60"})


@router.get("/metadata")
async def metadata(path: str = PathQ) -> dict[str, Any]:
    try:
        p, rel = fs.resolve(_root(), path)
    except fs.FileBrowserError as exc:
        raise _http(exc) from exc
    if not p.is_file():
        raise HTTPException(404, "file not found")
    if fs.file_kind(p.name) != "audio":
        raise HTTPException(400, "not an audio file")
    st = p.stat()
    tags = await asyncio.to_thread(fs.read_tags, p)
    stream: dict[str, Any] | None = None
    probe_error: str | None = None
    if ffmpeg_available():
        try:
            info = await probe(p)
            stream = {"codec": info.codec, "format": info.format_name, "duration": info.duration,
                      "bitrate": info.bitrate, "sample_rate": info.sample_rate, "channels": info.channels,
                      "bits": info.bits, "lossless": info.lossless}
        except AudioError as exc:
            probe_error = str(exc)
    with session_scope() as db:
        record = fs.library_record(db, rel)
    return {"path": rel, "name": p.name, "size": st.st_size, "mtime": st.st_mtime, "stream": stream,
            "probe_error": probe_error, **tags, "library": record}


class DeleteBody(BaseModel):
    path: str = Field(min_length=1, max_length=4096)
    dry_run: bool = False


@router.post("/delete")
async def delete(body: DeleteBody) -> dict[str, Any]:
    """Delete a file or folder from /music and forget the library tracks it contained.

    With ``dry_run`` nothing is touched; the response describes what would be removed.
    """
    ctx = get_ctx()
    root = ctx.env.music_dir
    try:
        if body.dry_run:
            path, rel = fs.check_deletable(root, body.path)
            files, size = await asyncio.to_thread(fs.count_tree, path)
            with session_scope() as db:
                return fs.delete_preview(db, rel, files, size, path.is_dir() and not path.is_symlink())
        done = await asyncio.to_thread(fs.delete_from_disk, root, body.path)
    except fs.FileBrowserError as exc:
        raise _http(exc) from exc
    with session_scope() as db:
        removed, updated = fs.forget_deleted(db, root, done.path)
    playlists = await asyncio.to_thread(fs.prune_playlists, root, done.path)
    fs.usage_cache.invalidate()
    log.info("deleted %s from the music library (%d files, %d bytes; %d library tracks removed)",
             done.path, done.files, done.bytes, removed)
    for e in done.errors[:20]:
        log.warning("delete error: %s", e)
    if ctx.scans is not None and done.files:
        ctx.scans.notify()  # let Navidrome pick up the removal
    ctx.health.check_disks()
    return {"ok": not done.errors, "path": done.path, "deleted_files": done.files, "freed_bytes": done.bytes,
            "library_removed": removed, "library_updated": updated, "playlists_updated": playlists,
            "errors": done.errors[:20]}
