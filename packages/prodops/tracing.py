"""Trace ids + log injection helper + stub correlator. Stdlib only."""

from __future__ import annotations

import logging
import uuid
from typing import Any

_TRACES: dict[str, dict[str, Any]] = {}


def new_trace(context: dict[str, Any] | None = None) -> str:
    """Create a trace id for ``context`` and remember the context."""
    trace_id = uuid.uuid4().hex[:16]
    _TRACES[trace_id] = dict(context or {})
    return trace_id


def inject(trace_id: str, record: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return ``record`` with ``trace_id`` injected (for log enrichment)."""
    out = dict(record or {})
    out["trace_id"] = trace_id
    return out


def log_with_trace(logger: logging.Logger, level: int, msg: str,
                   trace_id: str, **fields: Any) -> None:
    """Emit one log line carrying ``trace_id``."""
    payload = {"trace_id": trace_id}
    payload.update(fields)
    logger.log(level, "%s | %s", msg, payload)


def correlate(trace_id: str) -> dict[str, Any]:
    """Stub reader: return the stored context for ``trace_id``."""
    ctx = _TRACES.get(trace_id)
    if ctx is None:
        return {"trace_id": trace_id, "found": False, "spans": [],
                "context": {}}
    return {"trace_id": trace_id, "found": True, "context": dict(ctx),
            "spans": [{"trace_id": trace_id, "context": dict(ctx)}]}
