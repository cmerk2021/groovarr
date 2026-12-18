"""slskd REST API client (API v0).

Authentication uses the API key (``X-API-Key``) when configured, falling back to a
username/password login that yields a JWT bearer token.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any, Protocol
from urllib.parse import quote

import httpx

from app.core.logging import get_logger
from app.services.errors import AuthError, NotFound, ServiceError, ServiceUnavailable

log = get_logger("slskd")
SERVICE = "slskd"

# Transfer states as reported by slskd (flags rendered as "A, B")
STATE_SUCCEEDED = "Succeeded"
FAILED_STATES = ("Errored", "Cancelled", "Rejected", "TimedOut", "Aborted")


class SlskdApi(Protocol):
    async def check(self) -> dict[str, Any]: ...
    async def search(self, query: str, timeout_s: int) -> list[dict[str, Any]]: ...
    async def enqueue_download(self, username: str, filename: str, size: int) -> None: ...
    async def get_user_downloads(self, username: str) -> list[dict[str, Any]]: ...
    async def cancel_download(self, username: str, transfer_id: str, remove: bool = True) -> None: ...
    async def rescan_shares(self) -> None: ...
    async def stats(self) -> dict[str, Any]: ...
    async def downloads_dir(self) -> str | None: ...
    async def aclose(self) -> None: ...


def transfer_finished(state: str | None) -> bool:
    return bool(state) and "Completed" in (state or "")


def transfer_succeeded(state: str | None) -> bool:
    return transfer_finished(state) and STATE_SUCCEEDED in (state or "")


def transfer_failed(state: str | None) -> bool:
    return transfer_finished(state) and any(s in (state or "") for s in FAILED_STATES)


class SlskdClient:
    def __init__(self, base_url: str, api_key: str = "", username: str = "", password: str = "") -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.username = username
        self.password = password
        self._token: str | None = None
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0))
        self._login_lock = asyncio.Lock()

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _login(self) -> None:
        if not (self.username and self.password):
            raise AuthError(SERVICE, "no API key or username/password configured")
        async with self._login_lock:
            try:
                r = await self._client.post(
                    f"{self.base_url}/api/v0/session",
                    json={"username": self.username, "password": self.password},
                )
            except httpx.HTTPError as exc:
                raise ServiceUnavailable(SERVICE, f"cannot reach slskd at {self.base_url}: {exc.__class__.__name__}") from exc
            if r.status_code in (401, 403):
                raise AuthError(SERVICE, "slskd rejected the username/password", r.status_code)
            if r.status_code >= 400:
                raise ServiceUnavailable(SERVICE, f"login failed with HTTP {r.status_code}", r.status_code)
            self._token = r.json().get("token")

    async def _headers(self) -> dict[str, str]:
        if self.api_key:
            return {"X-API-Key": self.api_key}
        if not self._token:
            await self._login()
        return {"Authorization": f"Bearer {self._token}"}

    async def _request(self, method: str, path: str, *, retry_auth: bool = True, **kwargs: Any) -> httpx.Response:
        if not self.base_url:
            raise ServiceUnavailable(SERVICE, "slskd URL is not configured")
        headers = await self._headers()
        try:
            r = await self._client.request(method, f"{self.base_url}{path}", headers=headers, **kwargs)
        except httpx.TimeoutException as exc:
            raise ServiceUnavailable(SERVICE, "request timed out") from exc
        except httpx.HTTPError as exc:
            raise ServiceUnavailable(SERVICE, f"cannot reach slskd at {self.base_url}: {exc.__class__.__name__}") from exc
        if r.status_code == 401 and not self.api_key and retry_auth:
            self._token = None
            return await self._request(method, path, retry_auth=False, **kwargs)
        if r.status_code in (401, 403):
            raise AuthError(SERVICE, "slskd rejected the credentials (check the API key)", r.status_code)
        if r.status_code == 404:
            raise NotFound(SERVICE, f"{path} not found", 404)
        if r.status_code >= 500:
            detail = r.text.strip()[:200]
            raise ServiceUnavailable(SERVICE, f"HTTP {r.status_code}" + (f": {detail}" if detail else ""), r.status_code)
        if r.status_code >= 400:
            raise ServiceError(SERVICE, f"HTTP {r.status_code}: {r.text[:200]}", r.status_code)
        return r

    async def check(self) -> dict[str, Any]:
        r = await self._request("GET", "/api/v0/application")
        data = r.json()
        server = data.get("server") or {}
        state = server.get("state") or ""
        connected = bool(server.get("isConnected")) or "Connected" in state and "Disconnected" not in state
        if not connected:
            raise ServiceUnavailable(SERVICE, f"slskd is running but not connected to Soulseek ({state or 'unknown'})")
        version = (data.get("version") or {}).get("full") or (data.get("version") or {}).get("current") or ""
        return {"version": version, "state": state}

    async def search(self, query: str, timeout_s: int) -> list[dict[str, Any]]:
        search_id = str(uuid.uuid4())
        await self._request(
            "POST",
            "/api/v0/searches",
            json={
                "id": search_id,
                "searchText": query,
                "searchTimeout": timeout_s * 1000,
                "responseLimit": 200,
                "fileLimit": 10000,
                "filterResponses": True,
                "minimumResponseFileCount": 1,
            },
        )
        try:
            deadline = asyncio.get_running_loop().time() + timeout_s + 15
            while True:
                await asyncio.sleep(1.5)
                r = await self._request("GET", f"/api/v0/searches/{search_id}")
                st = r.json()
                if st.get("isComplete") or "Completed" in (st.get("state") or ""):
                    break
                if asyncio.get_running_loop().time() > deadline:
                    break
            r = await self._request("GET", f"/api/v0/searches/{search_id}/responses")
            responses = r.json()
            return responses if isinstance(responses, list) else []
        finally:
            try:
                await self._request("DELETE", f"/api/v0/searches/{search_id}")
            except ServiceError:
                pass

    async def enqueue_download(self, username: str, filename: str, size: int) -> None:
        await self._request(
            "POST",
            f"/api/v0/transfers/downloads/{quote(username, safe='')}",
            json=[{"filename": filename, "size": size}],
        )

    async def get_user_downloads(self, username: str) -> list[dict[str, Any]]:
        try:
            r = await self._request("GET", f"/api/v0/transfers/downloads/{quote(username, safe='')}")
        except NotFound:
            return []
        data = r.json() or {}
        files: list[dict[str, Any]] = []
        for d in data.get("directories") or []:
            files.extend(d.get("files") or [])
        return files

    async def cancel_download(self, username: str, transfer_id: str, remove: bool = True) -> None:
        try:
            await self._request(
                "DELETE",
                f"/api/v0/transfers/downloads/{quote(username, safe='')}/{quote(transfer_id, safe='')}",
                params={"remove": str(remove).lower()},
            )
        except NotFound:
            pass

    async def rescan_shares(self) -> None:
        await self._request("PUT", "/api/v0/shares")

    async def downloads_dir(self) -> str | None:
        try:
            r = await self._request("GET", "/api/v0/options")
        except ServiceError:
            return None
        return ((r.json() or {}).get("directories") or {}).get("downloads")

    async def stats(self) -> dict[str, Any]:
        """Transfer speed and share status for the dashboard (read-only)."""
        app = (await self._request("GET", "/api/v0/application")).json() or {}
        shares = app.get("shares") or {}
        if shares.get("scanning") or shares.get("scanPending"):
            share_status = "scanning"
        elif shares.get("faulted"):
            share_status = "unknown"
        elif shares:
            share_status = "ok"
        else:
            share_status = "unknown"
        speed = 0
        active = 0
        try:
            users = (await self._request("GET", "/api/v0/transfers/downloads")).json() or []
        except ServiceError:
            users = []
        for u in users:
            for d in u.get("directories") or []:
                for f in d.get("files") or []:
                    if "InProgress" in str(f.get("state") or ""):
                        active += 1
                        speed += int(f.get("averageSpeed") or 0)
        return {"transfer_speed_bps": speed, "active_transfers": active, "share_status": share_status}
