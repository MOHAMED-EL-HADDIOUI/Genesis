"""Dependency graph edges persisted in sqlite (duck-typed db)."""

from __future__ import annotations

import sqlite3
import time
from typing import Any

_SCHEMA = """
CREATE TABLE IF NOT EXISTS context_edges (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT NOT NULL DEFAULT '',
    src TEXT NOT NULL,
    dst TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'depends',
    ts TEXT NOT NULL DEFAULT ''
);
"""


def _conn(db: Any) -> Any:
    if isinstance(db, sqlite3.Connection) or hasattr(db, "execute"):
        return db
    if isinstance(db, str):
        return sqlite3.connect(db)
    raise TypeError(f"unsupported db handle: {type(db)!r}")


def add_edge(db: Any, src: str, dst: str, kind: str = "depends",
             project_id: str = "") -> dict[str, Any]:
    """Insert one directed edge; returns the edge record."""
    conn = _conn(db)
    conn.execute(_SCHEMA)
    ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    conn.execute(
        "INSERT INTO context_edges (project_id, src, dst, kind, ts) VALUES (?, ?, ?, ?, ?)",
        (project_id, src, dst, kind, ts),
    )
    try:
        conn.commit()
    except Exception:
        pass
    return {"project_id": project_id, "src": src, "dst": dst, "kind": kind, "ts": ts}


def neighbors(db: Any, node: str, project_id: str = "") -> list[dict[str, Any]]:
    """Return edges touching ``node`` (both directions)."""
    conn = _conn(db)
    conn.execute(_SCHEMA)
    try:
        if project_id:
            rows = conn.execute(
                "SELECT src, dst, kind FROM context_edges WHERE project_id = ? AND (src = ? OR dst = ?)",
                (project_id, node, node),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT src, dst, kind FROM context_edges WHERE src = ? OR dst = ?",
                (node, node),
            ).fetchall()
    except Exception:
        return []
    return [{"src": s, "dst": d, "kind": k} for s, d, k in rows]
