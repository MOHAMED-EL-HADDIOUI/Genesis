"""Project timeline: read-only UNION over append-only sources.

Combines ``audit_logs`` + ``deployments`` + ``test_runs`` + ``incidents``
+ ``approvals`` into ``[{ts, kind, title, ref}]`` ordered newest-first.
Immutable by construction: every source table is append-only (no UPDATE
or DELETE paths write to them from this module — it only SELECTs), so a
timeline entry can never be rewritten, only superseded by newer rows.
Tables missing on older databases are skipped. Stdlib only.
"""

from __future__ import annotations

import sqlite3
from typing import Any


def _tables(conn: sqlite3.Connection) -> set[str]:
    try:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
        return {str(r[0]) for r in rows}
    except sqlite3.Error:
        return set()


def timeline(
    conn: sqlite3.Connection,
    project_id: str,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Return the newest-first timeline for ``project_id``."""
    try:
        limit = max(1, min(int(limit), 200))
    except (TypeError, ValueError):
        limit = 50
    have = _tables(conn)
    parts: list[str] = []
    args: list[Any] = []

    if "audit_logs" in have:
        parts.append(
            "SELECT created_at AS ts, 'audit' AS kind,"
            " (action || ' ' || entity) AS title, entity_id AS ref"
            " FROM audit_logs WHERE entity_id = ? OR meta_json LIKE ?")
        args += [project_id, f"%{project_id}%"]
    if "deployments" in have:
        parts.append(
            "SELECT created_at AS ts, 'deployment' AS kind,"
            " (environment || ' → ' || status) AS title, id AS ref"
            " FROM deployments WHERE project_id = ?")
        args.append(project_id)
    if "test_runs" in have:
        parts.append(
            "SELECT created_at AS ts, 'test' AS kind,"
            " (suite || ' → ' || status) AS title, id AS ref"
            " FROM test_runs WHERE project_id = ?")
        args.append(project_id)
    if "incidents" in have:
        parts.append(
            "SELECT created_at AS ts, 'incident' AS kind,"
            " (severity || ': ' || title) AS title, id AS ref"
            " FROM incidents WHERE project_id = ?")
        args.append(project_id)
    if "approvals" in have:
        parts.append(
            "SELECT created_at AS ts, 'approval' AS kind,"
            " (kind || ' → ' || decision) AS title, id AS ref"
            " FROM approvals WHERE project_id = ?")
        args.append(project_id)

    if not parts:
        return []
    sql = " UNION ALL ".join(parts) + " ORDER BY ts DESC LIMIT ?"
    args.append(limit)
    try:
        rows = conn.execute(sql, args).fetchall()
    except sqlite3.Error:
        return []
    return [
        {"ts": r[0] or "", "kind": r[1], "title": r[2] or "", "ref": r[3] or ""}
        for r in rows
    ]
