"""Incident lifecycle over ``incidents`` / ``incident_events``.

``open_incident`` → ``add_event`` (notes, diagnosis steps, deployment
links) → ``resolve`` (diagnosis + resolution, stamps ``resolved_at``).
Stdlib only; takes a ``sqlite3`` connection.
"""

from __future__ import annotations

import sqlite3
from typing import Any

VALID_SEVERITIES = ("critical", "high", "medium", "low", "info")


def _gen_id() -> str:
    import uuid

    return uuid.uuid4().hex


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _ensure(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS incidents ("
        " id TEXT PRIMARY KEY, org_id TEXT NOT NULL,"
        " project_id TEXT NOT NULL DEFAULT '', title TEXT NOT NULL DEFAULT '',"
        " status TEXT NOT NULL DEFAULT 'open', severity TEXT NOT NULL DEFAULT 'medium',"
        " diagnosis TEXT NOT NULL DEFAULT '', resolution TEXT NOT NULL DEFAULT '',"
        " created_at TEXT NOT NULL, updated_at TEXT NOT NULL,"
        " resolved_at TEXT NOT NULL DEFAULT '')"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS incident_events ("
        " id TEXT PRIMARY KEY, incident_id TEXT NOT NULL,"
        " kind TEXT NOT NULL DEFAULT 'note', message TEXT NOT NULL DEFAULT '',"
        " created_at TEXT NOT NULL)"
    )


def _row(conn: sqlite3.Connection, incident_id: str) -> dict[str, Any] | None:
    r = conn.execute("SELECT * FROM incidents WHERE id = ?", (incident_id,)).fetchone()
    if r is None:
        return None
    return dict(r) if isinstance(r, dict) else {k: r[k] for k in r.keys()}


def open_incident(
    conn: sqlite3.Connection,
    org: str,
    project: str,
    title: str,
    severity: str = "medium",
    evidence: str = "",
) -> dict[str, Any]:
    """Open an incident and record the initial ``opened`` event. Returns it."""
    _ensure(conn)
    if not str(title or "").strip():
        raise ValueError("title is required")
    sev = str(severity or "medium").lower()
    if sev not in VALID_SEVERITIES:
        sev = "medium"
    now = _now()
    incident = {
        "id": _gen_id(), "org_id": org, "project_id": project,
        "title": str(title).strip()[:300], "status": "open", "severity": sev,
        "diagnosis": "", "resolution": "",
        "created_at": now, "updated_at": now, "resolved_at": "",
    }
    conn.execute(
        "INSERT INTO incidents(id, org_id, project_id, title, status, severity,"
        " diagnosis, resolution, created_at, updated_at, resolved_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        tuple(incident[k] for k in ("id", "org_id", "project_id", "title", "status",
                                    "severity", "diagnosis", "resolution",
                                    "created_at", "updated_at", "resolved_at")),
    )
    add_event(conn, incident["id"], kind="opened",
              message=str(evidence or f"Incident opened: {incident['title']}")[:2000])
    out = _row(conn, incident["id"])
    assert out is not None
    return out


def add_event(
    conn: sqlite3.Connection,
    incident_id: str,
    kind: str = "note",
    message: str = "",
) -> dict[str, Any]:
    """Append an event to an open (or any) incident. Returns the event."""
    _ensure(conn)
    if _row(conn, incident_id) is None:
        raise LookupError(f"incident {incident_id} not found")
    event = {"id": _gen_id(), "incident_id": incident_id,
             "kind": str(kind or "note")[:60], "message": str(message or "")[:2000],
             "created_at": _now()}
    conn.execute(
        "INSERT INTO incident_events(id, incident_id, kind, message, created_at)"
        " VALUES (?, ?, ?, ?, ?)",
        (event["id"], event["incident_id"], event["kind"], event["message"], event["created_at"]),
    )
    conn.execute("UPDATE incidents SET updated_at = ? WHERE id = ?",
                 (event["created_at"], incident_id))
    return event


def resolve(
    conn: sqlite3.Connection,
    incident_id: str,
    diagnosis: str = "",
    resolution: str = "",
) -> dict[str, Any]:
    """Resolve an incident. Returns the updated incident dict."""
    _ensure(conn)
    current = _row(conn, incident_id)
    if current is None:
        raise LookupError(f"incident {incident_id} not found")
    now = _now()
    conn.execute(
        "UPDATE incidents SET status = 'resolved', diagnosis = ?, resolution = ?,"
        " updated_at = ?, resolved_at = ? WHERE id = ?",
        (str(diagnosis or ""), str(resolution or ""), now, now, incident_id),
    )
    add_event(conn, incident_id, kind="resolved",
              message=str(resolution or "Incident resolved")[:2000])
    out = _row(conn, incident_id)
    assert out is not None
    return out


def list_incidents(conn: sqlite3.Connection, project: str) -> list[dict[str, Any]]:
    """List incidents for ``project`` (newest first) with event counts."""
    _ensure(conn)
    rows = conn.execute(
        "SELECT i.*, (SELECT COUNT(*) FROM incident_events e WHERE e.incident_id = i.id)"
        " AS event_count FROM incidents i WHERE i.project_id = ?"
        " ORDER BY i.created_at DESC", (project,)).fetchall()
    return [dict(r) if isinstance(r, dict) else {k: r[k] for k in r.keys()} for r in rows]


def list_events(conn: sqlite3.Connection, incident_id: str) -> list[dict[str, Any]]:
    """List events for one incident (oldest first)."""
    _ensure(conn)
    rows = conn.execute(
        "SELECT * FROM incident_events WHERE incident_id = ? ORDER BY created_at ASC",
        (incident_id,)).fetchall()
    return [dict(r) if isinstance(r, dict) else {k: r[k] for k in r.keys()} for r in rows]
