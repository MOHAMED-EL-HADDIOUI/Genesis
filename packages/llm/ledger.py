"""Spend ledger: record_usage + check_budget over sqlite3 (duck-typed db)."""

from __future__ import annotations

import sqlite3
import time
from typing import Any

from packages.shared.errors import BudgetExceededError

_SCHEMA = """
CREATE TABLE IF NOT EXISTS llm_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    project_id TEXT NOT NULL DEFAULT '',
    agent_name TEXT NOT NULL DEFAULT '',
    provider TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    cost_usd REAL NOT NULL DEFAULT 0.0
);
"""


def _connect(db: Any) -> sqlite3.Connection:
    if isinstance(db, sqlite3.Connection):
        return db
    if isinstance(db, str):
        conn = sqlite3.connect(db)
        return conn
    execute = getattr(db, "execute", None)
    if callable(execute):
        return db  # type: ignore[return-value]
    raise TypeError(f"unsupported db handle: {type(db)!r}")


def _ensure(conn: Any) -> None:
    conn.execute(_SCHEMA)
    try:
        conn.commit()
    except Exception:
        pass


def record_usage(
    db: Any,
    *,
    provider: str,
    model: str,
    input_tokens: int = 0,
    output_tokens: int = 0,
    cost_usd: float = 0.0,
    project_id: str = "",
    agent_name: str = "",
) -> dict[str, Any]:
    """Insert one usage row; returns the recorded summary."""
    conn = _connect(db)
    _ensure(conn)
    ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    conn.execute(
        "INSERT INTO llm_usage (ts, project_id, agent_name, provider, model,"
        " input_tokens, output_tokens, cost_usd) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (ts, project_id, agent_name, provider, model,
         int(input_tokens), int(output_tokens), float(cost_usd)),
    )
    try:
        conn.commit()
    except Exception:
        pass
    return {
        "ts": ts, "project_id": project_id, "agent_name": agent_name,
        "provider": provider, "model": model,
        "input_tokens": int(input_tokens), "output_tokens": int(output_tokens),
        "cost_usd": float(cost_usd),
    }


def total_spend(db: Any, *, project_id: str = "") -> float:
    """Sum recorded spend, optionally filtered by project."""
    conn = _connect(db)
    _ensure(conn)
    if project_id:
        row = conn.execute(
            "SELECT COALESCE(SUM(cost_usd), 0.0) FROM llm_usage WHERE project_id = ?",
            (project_id,),
        ).fetchone()
    else:
        row = conn.execute("SELECT COALESCE(SUM(cost_usd), 0.0) FROM llm_usage").fetchone()
    try:
        return float(row[0] if row else 0.0)
    except (TypeError, ValueError):
        return 0.0


def check_budget(db: Any, *, limit_usd: float, project_id: str = "") -> dict[str, Any]:
    """Return spend-vs-limit; raise BudgetExceededError when over limit."""
    spent = total_spend(db, project_id=project_id)
    remaining = float(limit_usd) - spent
    result = {"spent_usd": spent, "limit_usd": float(limit_usd),
              "remaining_usd": remaining, "project_id": project_id}
    if spent > float(limit_usd):
        raise BudgetExceededError(
            f"budget exceeded: spent ${spent:.4f} > limit ${limit_usd:.4f}",
            details=result,
        )
    return result
