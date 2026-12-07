"""In-process pub/sub feeding the single SSE stream (/api/events)."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from typing import Any


class EventBus:
    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[str]] = set()
        self._seq = 0

    def subscribe(self) -> asyncio.Queue[str]:
        q: asyncio.Queue[str] = asyncio.Queue(maxsize=1000)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[str]) -> None:
        self._subscribers.discard(q)

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)

    def publish(self, event: str, data: dict[str, Any] | None = None) -> None:
        self._seq += 1
        payload = json.dumps(
            {"type": event, "data": data or {}, "ts": datetime.now(UTC).isoformat()}, default=str
        )
        message = f"id: {self._seq}\nevent: {event}\ndata: {payload}\n\n"
        for q in list(self._subscribers):
            try:
                q.put_nowait(message)
            except asyncio.QueueFull:
                # A stuck client: drop it, the browser will reconnect and refetch.
                self._subscribers.discard(q)


bus = EventBus()
