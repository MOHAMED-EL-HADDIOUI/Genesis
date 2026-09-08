"""Project lifecycle state machine + ordered transitions. Stdlib only."""

from __future__ import annotations

import sqlite3
from typing import Any

STAGES = ("development", "review", "staging", "production",
          "monitoring", "maintenance", "upgrade", "retirement")

# Forward edges (+ rollback edges back to any earlier stage).
TRANSITIONS: dict[str, str] = {
    "development": "review",
    "review": "staging",
    "staging": "production",
    "production": "monitoring",
    "monitoring": "maintenance",
    "maintenance": "upgrade",
    "upgrade": "retirement",
}


def _ensure(conn: sqlite3.Connection) -> None:
    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(projects)").fetchall()}
    except sqlite3.Error:
        cols = set()
    if "lifecycle" not in cols:
        try:
            conn.execute("ALTER TABLE projects ADD COLUMN lifecycle"
                         " TEXT NOT NULL DEFAULT 'development'")
        except sqlite3.Error:
            pass


def current(conn: sqlite3.Connection, project_id: str) -> str:
    _ensure(conn)
    try:
        r = conn.execute("SELECT lifecycle FROM projects WHERE id = ?",
                         (project_id,)).fetchone()
        if r and r[0]:
            return str(r[0])
    except sqlite3.Error:
        pass
    return "development"


def allowed_moves(stage: str) -> dict[str, Any]:
    """Return ``{next, rollback[]}`` for ``stage``."""
    idx = STAGES.index(stage) if stage in STAGES else 0
    nxt = STAGES[idx + 1] if idx + 1 < len(STAGES) else None
    return {"next": nxt, "rollback": list(STAGES[:idx])}


def set_stage(conn: sqlite3.Connection, project_id: str,
              stage: str) -> dict[str, Any]:
    """Move a project to ``stage`` enforcing order.

    Forward moves must go exactly one step; backward moves (rollback to
    any earlier stage) are allowed; skips forward raise ValueError.
    Returns ``{project_id, from, to, rolled_back}``.
    """
    _ensure(conn)
    want = str(stage or "").strip().lower()
    if want not in STAGES:
        raise ValueError(f"unknown stage: {stage!r}; must be one of {list(STAGES)}")
    cur = current(conn, project_id)
    if want == cur:
        return {"project_id": project_id, "from": cur, "to": cur,
                "rolled_back": False}
    ci, wi = STAGES.index(cur), STAGES.index(want)
    if wi == ci + 1:
        rolled_back = False
    elif wi < ci:
        rolled_back = True  # rollback edge
    else:
        raise ValueError(f"cannot skip from {cur} to {want};"
                         f" next is {STAGES[ci + 1]}")
    try:
        conn.execute("UPDATE projects SET lifecycle = ? WHERE id = ?",
                     (want, project_id))
    except sqlite3.Error as exc:
        raise ValueError(f"lifecycle update failed: {exc}") from exc
    return {"project_id": project_id, "from": cur, "to": want,
            "rolled_back": rolled_back}
