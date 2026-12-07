"""Single-user authentication: first-run admin creation, login/logout, password change."""

from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select

from app.api.deps import client_ip, current_user, is_https, require_user
from app.core.context import get_ctx
from app.core.logging import get_logger
from app.core.security import (
    SESSION_COOKIE,
    SESSION_TTL_SECONDS,
    hash_password,
    hash_token,
    login_limiter,
    new_session_token,
    verify_password,
)
from app.db.models import AuthSession, User, utcnow
from app.db.session import session_scope

router = APIRouter(prefix="/auth", tags=["auth"])
log = get_logger("auth")


class Credentials(BaseModel):
    username: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.@-]+$")
    password: str = Field(min_length=1, max_length=256)


class NewAdmin(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9_.@-]+$")
    password: str = Field(min_length=8, max_length=256)


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=8, max_length=256)


def _user_count() -> int:
    with session_scope() as db:
        return db.scalar(select(func.count()).select_from(User)) or 0


def _issue_session(request: Request, response: Response, user_id: int) -> None:
    token = new_session_token()
    with session_scope() as db:
        db.execute(delete(AuthSession).where(AuthSession.expires_at < utcnow()))
        db.add(AuthSession(token_hash=hash_token(token), user_id=user_id,
                           expires_at=utcnow() + timedelta(seconds=SESSION_TTL_SECONDS)))
    mode = get_ctx().env.cookie_secure.lower()
    secure = is_https(request) if mode == "auto" else mode in ("1", "true", "yes")
    response.set_cookie(
        SESSION_COOKIE, token, max_age=SESSION_TTL_SECONDS, httponly=True, samesite="strict", secure=secure, path="/",
    )


@router.get("/status")
async def auth_status(request: Request) -> dict:
    user = current_user(request)
    ctx = get_ctx()
    return {
        "needs_admin": _user_count() == 0,
        "authenticated": user is not None,
        "username": user.username if user else None,
        "setup_complete": ctx.settings.current.setup_complete,
        "mock": ctx.env.mock_services,
    }


@router.post("/setup-admin")
async def setup_admin(body: NewAdmin, request: Request, response: Response) -> dict:
    if _user_count() > 0:
        raise HTTPException(status.HTTP_409_CONFLICT, "An admin account already exists")
    with session_scope() as db:
        user = User(username=body.username, password_hash=hash_password(body.password))
        db.add(user)
        db.flush()
        uid = user.id
    _issue_session(request, response, uid)
    log.info("admin account created")
    return {"ok": True, "username": body.username}


@router.post("/login")
async def login(body: Credentials, request: Request, response: Response) -> dict:
    ip = client_ip(request)
    wait = login_limiter.retry_after(ip)
    if wait > 0:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, f"Too many failed logins. Try again in {int(wait) + 1}s",
                            headers={"Retry-After": str(int(wait) + 1)})
    with session_scope() as db:
        user = db.scalar(select(User).where(User.username == body.username))
        ok = user is not None and verify_password(user.password_hash, body.password)
        uid = user.id if user else None
    if not ok or uid is None:
        login_limiter.record_failure(ip)
        log.warning("failed login", extra={"client": ip})
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid username or password")
    login_limiter.reset(ip)
    _issue_session(request, response, uid)
    return {"ok": True, "username": body.username}


@router.post("/logout")
async def logout(request: Request, response: Response) -> dict:
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        with session_scope() as db:
            db.execute(delete(AuthSession).where(AuthSession.token_hash == hash_token(token)))
    response.delete_cookie(SESSION_COOKIE, path="/")
    return {"ok": True}


@router.post("/change-password")
async def change_password(body: PasswordChange, request: Request, response: Response,
                          user: User = Depends(require_user)) -> dict:
    with session_scope() as db:
        u = db.get(User, user.id)
        assert u is not None
        if not verify_password(u.password_hash, body.current_password):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Current password is incorrect")
        u.password_hash = hash_password(body.new_password)
        db.execute(delete(AuthSession).where(AuthSession.user_id == u.id))
    _issue_session(request, response, user.id)
    return {"ok": True}
