"""SLO CRUD helpers + windowed evaluation. Stdlib only."""

from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _ensure(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS slos ("
        " id TEXT PRIMARY KEY, org_id TEXT NOT NULL,"
        " project_id TEXT NOT NULL DEFAULT '', name TEXT NOT NULL DEFAULT '',"
        " availability REAL NOT NULL DEFAULT 99.9,"
        " latency_p95_ms REAL NOT NULL DEFAULT 500,"
        " error_rate REAL NOT NULL DEFAULT 0.01,"
        " window TEXT NOT NULL DEFAULT '30d', created_at TEXT NOT NULL)"
    )


def _row(d: Any) -> dict[str, Any]:
    return dict(d) if isinstance(d, dict) else {k: d[k] for k in d.keys()}


def create(conn: sqlite3.Connection, org: str, project: str, name: str,
           availability: float = 99.9, latency_p95_ms: float = 500.0,
           error_rate: float = 0.01, window: str = "30d") -> dict[str, Any]:
    """Insert one SLO row. Returns it as a dict."""
    _ensure(conn)
    if not str(name or "").strip():
        raise ValueError("name is required")
    row = {
        "id": uuid.uuid4().hex, "org_id": org, "project_id": project,
        "name": str(name).strip()[:200],
        "availability": float(availability),
        "latency_p95_ms": float(latency_p95_ms),
        "error_rate": float(error_rate),
        "window": str(window or "30d")[:20], "created_at": _now(),
    }
    conn.execute(
        "INSERT INTO slos(id, org_id, project_id, name, availability,"
        " latency_p95_ms, error_rate, window, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        tuple(row[k] for k in ("id", "org_id", "project_id", "name",
                               "availability", "latency_p95_ms",
                               "error_rate", "window", "created_at")),
    )
    return row


def get(conn: sqlite3.Connection, slo_id: str) -> dict[str, Any] | None:
    _ensure(conn)
    r = conn.execute("SELECT * FROM slos WHERE id = ?", (slo_id,)).fetchone()
    return _row(r) if r else None


def list_for_project(conn: sqlite3.Connection, project: str) -> list[dict[str, Any]]:
    _ensure(conn)
    rows = conn.execute(
        "SELECT * FROM slos WHERE project_id = ? ORDER BY created_at ASC",
        (project,)).fetchall()
    return [_row(r) for r in rows]


def update(conn: sqlite3.Connection, slo_id: str,
           fields: dict[str, Any]) -> dict[str, Any] | None:
    """Patch mutable SLO fields. Returns the updated row or None."""
    _ensure(conn)
    allowed = ("name", "availability", "latency_p95_ms", "error_rate", "window")
    sets, args = [], []
    for key in allowed:
        if key in (fields or {}):
            val = fields[key]
            if key == "name":
                val = str(val or "").strip()[:200]
            elif key == "window":
                val = str(val or "30d")[:20]
            else:
                val = float(val)
            sets.append(f"{key} = ?")
            args.append(val)
    if sets:
        args.append(slo_id)
        conn.execute(f"UPDATE slos SET {', '.join(sets)} WHERE id = ?", args)
    return get(conn, slo_id)


def delete(conn: sqlite3.Connection, slo_id: str) -> bool:
    _ensure(conn)
    cur = conn.execute("DELETE FROM slos WHERE id = ?", (slo_id,))
    return (cur.rowcount or 0) > 0


def evaluate(measurements: dict[str, Any],
             slo: dict[str, Any]) -> dict[str, Any]:
    """Compare ``measurements`` against ``slo`` targets.

    ``measurements`` may carry ``availability`` (%), ``latency_p95`` (ms)
    and ``error_rate`` (fraction). Returns ``{met, breaches[]}`` where each
    breach is ``{metric, target, observed}``.
    """
    m = dict(measurements or {})
    s = dict(slo or {})
    breaches: list[dict[str, Any]] = []
    checks = (
        ("availability", float(m.get("availability", 100.0)),
         float(s.get("availability", 99.9)), "ge"),
        ("latency_p95", float(m.get("latency_p95",
                                   m.get("latency_p95_ms", 0.0))),
         float(s.get("latency_p95_ms", s.get("latency_p95", 500.0))), "le"),
        ("error_rate", float(m.get("error_rate", 0.0)),
         float(s.get("error_rate", 0.01)), "le"),
    )
    for metric, observed, target, direction in checks:
        bad = observed < target if direction == "ge" else observed > target
        if bad:
            breaches.append({"metric": metric, "target": target,
                             "observed": observed})
    return {"met": not breaches, "breaches": breaches,
            "window": str(s.get("window") or "30d")}
