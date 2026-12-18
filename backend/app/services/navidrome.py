"""Navidrome via the Subsonic API with salted-token authentication."""

from __future__ import annotations

import hashlib
import secrets
from typing import Any, Protocol

import httpx

from app.services.errors import AuthError, ServiceError, ServiceUnavailable

SERVICE = "navidrome"
API_VERSION = "1.16.1"
CLIENT_NAME = "groovarr"


def subsonic_token(password: str, salt: str) -> str:
    """Subsonic token: md5(password + salt) as lowercase hex."""
    return hashlib.md5((password + salt).encode("utf-8")).hexdigest()  # noqa: S324 - mandated by the Subsonic spec


def auth_params(username: str, password: str, salt: str | None = None) -> dict[str, str]:
    salt = salt or secrets.token_hex(8)
    return {
        "u": username,
        "t": subsonic_token(password, salt),
        "s": salt,
        "v": API_VERSION,
        "c": CLIENT_NAME,
        "f": "json",
    }


class NavidromeApi(Protocol):
    async def check(self) -> dict[str, Any]: ...
    async def start_scan(self) -> None: ...
    async def scan_status(self) -> dict[str, Any]: ...
    async def stats(self) -> dict[str, Any]: ...
    async def aclose(self) -> None: ...


class NavidromeClient:
    def __init__(self, base_url: str, username: str, password: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.username = username
        self.password = password
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=10.0))

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _call(self, endpoint: str, **params: str) -> dict[str, Any]:
        if not self.base_url:
            raise ServiceUnavailable(SERVICE, "Navidrome URL is not configured")
        if not (self.username and self.password):
            raise AuthError(SERVICE, "Navidrome username/password are not configured")
        try:
            r = await self._client.get(
                f"{self.base_url}/rest/{endpoint}.view", params={**auth_params(self.username, self.password), **params}
            )
        except httpx.HTTPError as exc:
            raise ServiceUnavailable(SERVICE, f"cannot reach Navidrome at {self.base_url}: {exc.__class__.__name__}") from exc
        if r.status_code >= 500:
            raise ServiceUnavailable(SERVICE, f"HTTP {r.status_code}", r.status_code)
        if r.status_code == 404:
            raise ServiceError(SERVICE, "Subsonic API not found at this URL (check the base URL)", 404)
        try:
            body = r.json().get("subsonic-response") or {}
        except ValueError as exc:
            raise ServiceError(SERVICE, "unexpected response (is this a Navidrome URL?)") from exc
        if body.get("status") != "ok":
            err = body.get("error") or {}
            code = err.get("code")
            msg = err.get("message") or "unknown error"
            if code in (40, 41, 50):
                raise AuthError(SERVICE, f"authentication failed: {msg}", code)
            raise ServiceError(SERVICE, msg, code)
        return body

    async def check(self) -> dict[str, Any]:
        body = await self._call("ping")
        return {"version": body.get("serverVersion") or body.get("version"), "type": body.get("type")}

    async def start_scan(self) -> None:
        await self._call("startScan")

    async def scan_status(self) -> dict[str, Any]:
        body = await self._call("getScanStatus")
        return body.get("scanStatus") or {}

    async def stats(self) -> dict[str, Any]:
        """A few glanceable numbers for the dashboard: total songs and when the last scan finished."""
        st = await self.scan_status()
        return {
            "total_songs": st.get("count"),
            "last_scan": st.get("lastScan") or None,
            "scanning": bool(st.get("scanning")),
        }
