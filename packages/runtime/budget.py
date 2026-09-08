"""Cost enforcement over ``model_usage`` vs ``budgets`` (v0.3 B2).

States: ``ok`` (pct < 0.8), ``warn`` (0.8 <= pct < 1.0),
``blocked`` (pct >= 1.0).
"""

from __future__ import annotations

from typing import Any

WARN_THRESHOLD = 0.8
BLOCK_THRESHOLD = 1.0
DEFAULT_LIMIT_USD = 100.0


class BudgetBlockedError(Exception):
    """Raised when spend has reached the budget limit (HTTP 402)."""


def _ensure_tables(conn) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS model_usage ("
        " id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT,"
        " run_id TEXT, model TEXT NOT NULL, provider TEXT NOT NULL DEFAULT '',"
        " prompt_tokens INTEGER NOT NULL DEFAULT 0,"
        " completion_tokens INTEGER NOT NULL DEFAULT 0,"
        " cost_usd REAL NOT NULL DEFAULT 0.0, created_at TEXT NOT NULL)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS budgets ("
        " id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL DEFAULT '',"
        " period TEXT NOT NULL DEFAULT 'monthly', limit_usd REAL NOT NULL DEFAULT 100.0,"
        " spent_usd REAL NOT NULL DEFAULT 0.0, created_at TEXT NOT NULL,"
        " updated_at TEXT NOT NULL, UNIQUE(org_id, project_id, period))"
    )


def check_budget(conn, org_id: str, project_id: str = "") -> dict[str, Any]:
    """Return ``{spent, limit, pct, state, scope}`` for an org/project.

    Prefers a project-scoped budget row, else the org-wide row
    (``project_id = ''``), else the default limit. Spend is the live
    ``SUM(cost_usd)`` from ``model_usage`` (project-scoped when a
    project budget applies, org-wide otherwise).
    """
    _ensure_tables(conn)
    org = str(org_id)
    proj = str(project_id or "")
    limit = DEFAULT_LIMIT_USD
    scope = "default"
    if proj:
        row = conn.execute(
            "SELECT limit_usd FROM budgets WHERE org_id = ? AND project_id = ? LIMIT 1",
            (org, proj),
        ).fetchone()
        if row is not None:
            limit = float(row[0] or 0.0)
            scope = "project"
    if scope == "default":
        row = conn.execute(
            "SELECT limit_usd FROM budgets WHERE org_id = ? AND project_id = '' LIMIT 1",
            (org,),
        ).fetchone()
        if row is not None:
            limit = float(row[0] or 0.0)
            scope = "org"
    if proj and scope == "project":
        usage = conn.execute(
            "SELECT COALESCE(SUM(cost_usd), 0) FROM model_usage WHERE org_id = ? AND project_id = ?",
            (org, proj),
        ).fetchone()
    else:
        usage = conn.execute(
            "SELECT COALESCE(SUM(cost_usd), 0) FROM model_usage WHERE org_id = ?", (org,)
        ).fetchone()
    spent = float((usage[0] if usage else 0.0) or 0.0)
    limit_f = float(limit or 0.0)
    pct = (spent / limit_f) if limit_f > 0 else (0.0 if spent <= 0 else 1.0)
    if pct >= BLOCK_THRESHOLD:
        state = "blocked"
    elif pct >= WARN_THRESHOLD:
        state = "warn"
    else:
        state = "ok"
    return {
        "spent": spent,
        "limit": limit_f,
        "pct": pct,
        "state": state,
        "scope": scope,
    }


def enforce_budget(conn, org_id: str, project_id: str = "") -> dict[str, Any]:
    """Return the budget state or raise :class:`BudgetBlockedError`."""
    state = check_budget(conn, org_id, project_id)
    if state["state"] == "blocked":
        raise BudgetBlockedError(
            f"budget exceeded: spent ${state['spent']:.4f} of ${state['limit']:.4f}"
        )
    return state


__all__ = [
    "WARN_THRESHOLD",
    "BLOCK_THRESHOLD",
    "DEFAULT_LIMIT_USD",
    "BudgetBlockedError",
    "check_budget",
    "enforce_budget",
]
