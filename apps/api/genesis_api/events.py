"""In-memory event bus with Server-Sent Events formatting.

The bus keeps a bounded global log (for polling / history) and fans each
published event out to every active subscriber queue. It is deliberately
dependency-free so unit tests and the SSE endpoint share one code path.
"""

from __future__ import annotations

import json
import queue
import threading
import time
from collections import deque
from typing import Any

_MAX_EVENTS = 1000

_lock = threading.Lock()
_seq = 0
_event_log: deque[dict[str, Any]] = deque(maxlen=_MAX_EVENTS)
_subscribers: set["queue.Queue[dict[str, Any]]"] = set()


def _next_seq() -> int:
    global _seq
    with _lock:
        _seq += 1
        return _seq


def publish(project_id: str, event: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
    """Publish ``event`` for ``project_id`` and fan out to subscribers."""
    record = {
        "seq": _next_seq(),
        "project_id": str(project_id),
        "event": str(event),
        "data": dict(data or {}),
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    with _lock:
        _event_log.append(record)
        dead: list[queue.Queue] = []
        for q in _subscribers:
            try:
                q.put_nowait(record)
            except queue.Full:
                dead.append(q)
        for q in dead:
            _subscribers.discard(q)
    return record


def subscribe(maxsize: int = 100) -> "queue.Queue[dict[str, Any]]":
    """Create a subscriber queue that receives future published events."""
    q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=maxsize)
    with _lock:
        _subscribers.add(q)
    return q


def unsubscribe(q: "queue.Queue[dict[str, Any]]") -> None:
    """Remove a subscriber queue created by :func:`subscribe`."""
    with _lock:
        _subscribers.discard(q)


def list_events(project_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
    """Return recent events, optionally filtered by ``project_id``."""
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
    """Format one event record as a Server-Sent Events frame."""
    payload = json.dumps(
        {
            "seq": record.get("seq"),
            "project_id": record.get("project_id"),
            "event": record.get("event"),
            "data": record.get("data", {}),
            "ts": record.get("ts"),
        },
        separators=(",", ":"),
    )
    event_name = str(record.get("event", "message")).replace("\n", " ")
    return f"id: {record.get('seq', 0)}\nevent: {event_name}\ndata: {payload}\n\n"


def clear() -> None:
    """Reset the bus (used by tests)."""
    global _seq
    with _lock:
        _event_log.clear()
        _seq = 0
