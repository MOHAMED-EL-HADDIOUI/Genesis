"""Billing: per-project/agent spend summaries over the llm_usage table."""

from __future__ import annotations

import sqlite3
from typing import Any


def _connect(db: Any) -> tuple[Any, bool]:
    if isinstance(db, str):
        return sqlite3.connect(db), True
    if isinstance(db, sqlite3.Connection) or hasattr(db, "execute"):
        return db, False
    raise TypeError(f"unsupported db handle: {type(db)!r}")


def _ensure(conn: Any) -> None:
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS llm_usage (id INTEGER PRIMARY KEY AUTOINCREMENT,"
            " ts TEXT NOT NULL, project_id TEXT NOT NULL DEFAULT '', agent_name TEXT NOT NULL DEFAULT '',"
            " provider TEXT NOT NULL DEFAULT '', model TEXT NOT NULL DEFAULT '',"
            " input_tokens INTEGER NOT NULL DEFAULT 0, output_tokens INTEGER NOT NULL DEFAULT 0,"
            " cost_usd REAL NOT NULL DEFAULT 0.0)"
        )
    except Exception:
        pass


def spend_by_project(db: Any) -> list[dict[str, Any]]:
    """Return [{project_id, total_usd, runs}] ordered by spend desc."""
    conn, close = _connect(db)
    try:
        _ensure(conn)
        try:
            rows = conn.execute(
                "SELECT project_id, COALESCE(SUM(cost_usd),0), COUNT(*) FROM llm_usage GROUP BY project_id"
            ).fetchall()
        except Exception:
            return []
        return [{"project_id": str(p), "total_usd": round(float(t), 6), "runs": int(c)}
                for p, t, c in rows]
    finally:
        if close:
            conn.close()


def spend_by_agent(db: Any, project_id: str = "") -> list[dict[str, Any]]:
    """Return [{agent_name, total_usd, tokens}] optionally filtered by project."""
    conn, close = _connect(db)
    try:
        _ensure(conn)
        try:
            if project_id:
                rows = conn.execute(
                    "SELECT agent_name, COALESCE(SUM(cost_usd),0),"
                    " COALESCE(SUM(input_tokens+output_tokens),0) FROM llm_usage"
                    " WHERE project_id=? GROUP BY agent_name",
                    (project_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT agent_name, COALESCE(SUM(cost_usd),0),"
                    " COALESCE(SUM(input_tokens+output_tokens),0) FROM llm_usage GROUP BY agent_name"
                ).fetchall()
        except Exception:
            return []
        return [{"agent_name": str(a), "total_usd": round(float(t), 6), "tokens": int(tok)}
                for a, t, tok in rows]
    finally:
        if close:
            conn.close()


def budget_status(db: Any, limit_usd: float, project_id: str = "") -> dict[str, Any]:
    """Return {spent_usd, limit_usd, remaining_usd, over}."""
    conn, close = _connect(db)
    try:
        _ensure(conn)
        try:
            if project_id:
                row = conn.execute(
                    "SELECT COALESCE(SUM(cost_usd),0) FROM llm_usage WHERE project_id=?",
                    (project_id,),
                ).fetchone()
            else:
                row = conn.execute("SELECT COALESCE(SUM(cost_usd),0) FROM llm_usage").fetchone()
            spent = float(row[0]) if row else 0.0
        except Exception:
            spent = 0.0
        return {"spent_usd": spent, "limit_usd": float(limit_usd),
                "remaining_usd": float(limit_usd) - spent,
                "over": spent > float(limit_usd), "project_id": project_id}
    finally:
        if close:
            conn.close()
