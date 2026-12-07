"""Shared API dependencies."""

from __future__ import annotations

from datetime import timedelta

from fastapi import HTTPException, Request, status
from sqlalchemy import select

from app.core.context import AppContext, get_ctx
from app.core.security import SESSION_COOKIE, hash_token
from app.db.models import AuthSession, User, utcnow
from app.db.session import session_scope


def ctx_dep() -> AppContext:
    return get_ctx()


def current_user(request: Request) -> User | None:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    with session_scope() as db:
        sess = db.scalar(select(AuthSession).where(AuthSession.token_hash == hash_token(token)))
        if sess is None or sess.expires_at < utcnow():
            return None
        # sliding expiry, refreshed at most daily
        if sess.expires_at - utcnow() < timedelta(days=29):
            sess.expires_at = utcnow() + timedelta(days=30)
        user = db.get(User, sess.user_id)
        if user is not None:
            db.expunge(user)
        return user


async def require_user(request: Request) -> User:
    user = current_user(request)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    return user


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def is_https(request: Request) -> bool:
    proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    return proto.split(",")[0].strip().lower() == "https"
