"""Scoped key-value memory over the ``memory_entries`` table.

Scopes: ``global`` (org='', project=''), ``org`` (org set), ``project``
(org + project set), ``agent`` (org + project set, key namespaced as
``"<agent>:<key>"`` — the table has no agent column). ``put`` appends;
``get`` returns the latest value. Stdlib only.
"""

from __future__ import annotations

import sqlite3
from typing import Any

VALID_SCOPES = ("global", "org", "project", "agent")


def _gen_id() -> str:
    import uuid

    return uuid.uuid4().hex


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _ensure(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS memory_entries ("
        " id TEXT PRIMARY KEY, org_id TEXT NOT NULL,"
        " project_id TEXT NOT NULL DEFAULT '', scope TEXT NOT NULL DEFAULT 'project',"
        " key TEXT NOT NULL DEFAULT '', value TEXT NOT NULL DEFAULT '',"
        " created_at TEXT NOT NULL)"
    )


def _storage_key(scope: str, key: str, agent: str) -> tuple[str, str, str]:
    if scope not in VALID_SCOPES:
        raise ValueError(f"scope must be one of {list(VALID_SCOPES)}")
    key = str(key or "").strip()
    if not key:
        raise ValueError("key is required")
    if scope == "agent":
        if not str(agent or "").strip():
            raise ValueError("agent is required for agent scope")
        return scope, f"{agent}:{key}", str(agent)
    return scope, key, ""


def put(
    conn: sqlite3.Connection,
    key: str,
    value: str,
    scope: str = "project",
    org: str = "",
    project: str = "",
    agent: str = "",
) -> dict[str, Any]:
    """Store ``value`` under ``key`` in ``scope``. Returns the entry dict."""
    _ensure(conn)
    store_scope, store_key, _ = _storage_key(scope, key, agent)
    entry = {
        "id": _gen_id(),
        "org_id": "" if scope == "global" else str(org or ""),
        "project_id": str(project or "") if scope in ("project", "agent") else "",
        "scope": store_scope, "key": store_key,
        "value": str(value if value is not None else ""),
        "created_at": _now(),
    }
    conn.execute(
        "INSERT INTO memory_entries(id, org_id, project_id, scope, key, value, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (entry["id"], entry["org_id"], entry["project_id"], entry["scope"],
         entry["key"], entry["value"], entry["created_at"]),
    )
    return entry


def get(
    conn: sqlite3.Connection,
    key: str,
    scope: str = "project",
    org: str = "",
    project: str = "",
    agent: str = "",
) -> str | None:
    """Return the latest value for ``key`` in ``scope`` (None when absent)."""
    _ensure(conn)
    store_scope, store_key, _ = _storage_key(scope, key, agent)
    org_id = "" if scope == "global" else str(org or "")
    project_id = str(project or "") if scope in ("project", "agent") else ""
    row = conn.execute(
        "SELECT value FROM memory_entries WHERE org_id = ? AND project_id = ?"
        " AND scope = ? AND key = ? ORDER BY rowid DESC LIMIT 1",
        (org_id, project_id, store_scope, store_key),
    ).fetchone()
    if row is None:
        return None
    return str(row[0] if not hasattr(row, "keys") else row["value"])


def recent(
    conn: sqlite3.Connection,
    org: str = "",
    project: str = "",
    limit: int = 20,
    scope: str | None = None,
) -> list[dict[str, Any]]:
    """Newest entries first (global rows included when unscoped)."""
    _ensure(conn)
    try:
        limit = max(1, min(int(limit), 200))
    except (TypeError, ValueError):
        limit = 20
    args: list[Any] = []
    where = ""
    if org or project:
        where = "WHERE (org_id = ? AND project_id = ?) OR (org_id = '' AND scope = 'global')"
        args = [str(org or ""), str(project or "")]
    if scope:
        where += (" AND " if where else "WHERE ") + "scope = ?"
        args.append(scope)
    rows = conn.execute(
        f"SELECT org_id, project_id, scope, key, value, created_at FROM memory_entries"
        f" {where} ORDER BY rowid DESC LIMIT ?", (*args, limit),
    ).fetchall()
    return [dict(r) if isinstance(r, dict) else {k: r[k] for k in r.keys()} for r in rows]
