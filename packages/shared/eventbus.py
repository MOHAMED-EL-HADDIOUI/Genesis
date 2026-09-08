"""Thin event-bus wrapper.

Re-exports the canonical API event bus when importable
(``apps/api/genesis_api/events.py``); otherwise falls back to a small
stdlib-only in-memory bus with the same function names.
"""

from __future__ import annotations

import queue
import threading
import time
from collections import deque
from typing import Any

try:  # Prefer the canonical implementation when on the path.
    from apps.api.genesis_api import events as _canonical  # type: ignore

    publish = _canonical.publish
    subscribe = _canonical.subscribe
    unsubscribe = _canonical.unsubscribe
    list_events = _canonical.list_events
    format_sse = _canonical.format_sse
    clear = _canonical.clear
    __wrapped__ = "canonical"
except Exception:  # Fallback: minimal local bus with identical API.
    __wrapped__ = "local-fallback"

    _MAX_EVENTS = 1000
    _lock = threading.Lock()
    _seq = 0
    _event_log: deque[dict[str, Any]] = deque(maxlen=_MAX_EVENTS)
    _subscribers: set[queue.Queue[dict[str, Any]]] = set()

    def _next_seq() -> int:
        global _seq
        with _lock:
            _seq += 1
            return _seq

    def publish(project_id: str, event: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
        """Publish ``event`` for ``project_id`` to the local bus."""
        record = {
            "seq": _next_seq(),
            "project_id": str(project_id),
            "event": str(event),
            "data": dict(data or {}),
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        with _lock:
            _event_log.append(record)
            for q in list(_subscribers):
                try:
                    q.put_nowait(record)
                except queue.Full:
                    _subscribers.discard(q)
        return record

    def subscribe(maxsize: int = 100) -> queue.Queue[dict[str, Any]]:
        """Create a subscriber queue receiving future events."""
        q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=maxsize)
        with _lock:
            _subscribers.add(q)
        return q

    def unsubscribe(q: queue.Queue[dict[str, Any]]) -> None:
        """Remove a subscriber queue."""
        with _lock:
            _subscribers.discard(q)

    def list_events(
        project_id: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        """Return recent events, optionally filtered by project."""
        try:
            count = max(1, min(int(limit), _MAX_EVENTS))
        except (TypeError, ValueError):
            count = 100
        with _lock:
            items = list(_event_log)
        if project_id is not None:
            pid = str(project_id)
            items = [e for e in items if e.get("project_id") == pid]
        return items[-count:]

    def format_sse(record: dict[str, Any]) -> str:
        """Format one record as an SSE frame."""
        import json as _json

        payload = _json.dumps(
            {
                "seq": record.get("seq"),
                "project_id": record.get("project_id"),
                "event": record.get("event"),
                "data": record.get("data", {}),
                "ts": record.get("ts"),
            },
            separators=(",", ":"),
        )
        name = str(record.get("event", "message")).replace("\n", " ")
        return f"id: {record.get('seq', 0)}\nevent: {name}\ndata: {payload}\n\n"

    def clear() -> None:
        """Reset the local bus."""
        global _seq
        with _lock:
            _event_log.clear()
            _seq = 0


__all__ = ["publish", "subscribe", "unsubscribe", "list_events", "format_sse", "clear"]
