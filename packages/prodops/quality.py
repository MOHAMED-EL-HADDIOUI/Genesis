"""Agent quality scoring from runs/evals/issues + regression store. Stdlib only."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _ensure(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS quality_scores ("
        " id TEXT PRIMARY KEY, org_id TEXT NOT NULL DEFAULT '',"
        " agent TEXT NOT NULL DEFAULT '', window TEXT NOT NULL DEFAULT '30d',"
        " score_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS quality_regressions ("
        " id TEXT PRIMARY KEY, org_id TEXT NOT NULL DEFAULT '',"
        " agent TEXT NOT NULL DEFAULT '', prompt TEXT NOT NULL DEFAULT '',"
        " model TEXT NOT NULL DEFAULT '', task TEXT NOT NULL DEFAULT '',"
        " expected TEXT NOT NULL DEFAULT '', actual TEXT NOT NULL DEFAULT '',"
        " score REAL NOT NULL DEFAULT 0, created_at TEXT NOT NULL)"
    )


def _tables(conn: sqlite3.Connection) -> set[str]:
    try:
        return {str(r[0]) for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()}
    except sqlite3.Error:
        return set()


def _count(conn: sqlite3.Connection, sql: str, args: tuple = ()) -> int:
    try:
        r = conn.execute(sql, args).fetchone()
        return int(r[0]) if r and r[0] is not None else 0
    except sqlite3.Error:
        return 0


def compute_quality(conn: sqlite3.Connection, agent: str,
                    project_id: str | None = None) -> dict[str, Any]:
    """Score ``agent`` 0-100 from runs/evals/issues/deployments/budgets.

    Signals: run success rate, test pass share, open findings penalty,
    rollback penalty, repair cost/latency drag, approval rejections.
    Missing tables degrade to neutral (0.5) components.
    """
    _ensure(conn)
    have = _tables(conn)
    proj = " AND project_id = ?" if project_id else ""
    pargs: tuple = (project_id,) if project_id else ()

    comps: dict[str, float] = {}
    if "agent_runs" in have:
        tot = _count(conn, f"SELECT COUNT(*) FROM agent_runs WHERE agent = ?{proj}",
                     (agent,) + pargs)
        ok = _count(conn, f"SELECT COUNT(*) FROM agent_runs WHERE agent = ?{proj}"
                     " AND status IN ('ok','success','completed','succeeded')",
                    (agent,) + pargs)
        comps["success"] = (ok / tot) if tot else 0.5
        lat_penalty = 0.0
        try:
            rows = conn.execute(
                f"SELECT usage_json FROM agent_runs WHERE agent = ?{proj} LIMIT 100",
                (agent,) + pargs).fetchall()
            lats = []
            for rr in rows:
                try:
                    u = json.loads((rr[0] or "{}"))
                    for k in ("latency_ms", "duration_ms", "latency"):
                        if k in u:
                            lats.append(float(u[k]))
                            break
                except (ValueError, TypeError):
                    continue
            if lats and sum(lats) / len(lats) > 120000:
                lat_penalty = 5.0
        except sqlite3.Error:
            pass
        comps["_lat_penalty"] = lat_penalty
    else:
        comps["success"] = 0.5
        comps["_lat_penalty"] = 0.0

    if "test_runs" in have and project_id:
        try:
            rows = conn.execute(
                "SELECT passed, failed FROM test_runs WHERE project_id = ?"
                " ORDER BY created_at DESC LIMIT 20", (project_id,)).fetchall()
            p = sum(int(r[0] or 0) for r in rows)
            f = sum(int(r[1] or 0) for r in rows)
            comps["test_pass"] = (p / (p + f)) if (p + f) else 0.5
        except sqlite3.Error:
            comps["test_pass"] = 0.5
    else:
        comps["test_pass"] = 0.5

    if "agent_evals" in have:
        try:
            r = conn.execute(
                "SELECT AVG(correctness), AVG(security_score), COUNT(*) FROM agent_evals"
                + (" WHERE agent = ?" if not project_id else
                   " WHERE agent = ? AND project_id = ?"),
                (agent,) + pargs if project_id else (agent,)).fetchone()
            n = int(r[2] or 0)
            if n:
                comps["eval"] = ((float(r[0] or 0) + float(r[1] or 0)) / 2.0)
            else:
                comps["eval"] = 0.5
        except sqlite3.Error:
            comps["eval"] = 0.5
    else:
        comps["eval"] = 0.5

    findings = 0
    if "issues" in have and project_id:
        findings = _count(conn, "SELECT COUNT(*) FROM issues WHERE project_id = ?"
                          " AND status != 'resolved'", (project_id,))
    comps["findings"] = max(0.0, 1.0 - min(1.0, findings / 10.0))

    rollbacks = 0
    if "deployments" in have and project_id:
        rollbacks = _count(conn, "SELECT COUNT(*) FROM deployments"
                           " WHERE project_id = ? AND status = 'rolled_back'",
                           (project_id,))
    comps["reliability"] = max(0.0, 1.0 - min(1.0, rollbacks / 5.0))

    rejections = 0
    if "approvals" in have and project_id:
        rejections = _count(conn, "SELECT COUNT(*) FROM approvals"
                            " WHERE project_id = ? AND decision = 'rejected'",
                            (project_id,))
    comps["governance"] = max(0.0, 1.0 - min(1.0, rejections / 5.0))

    cost_drag = 0.0
    if "model_usage" in have and project_id:
        try:
            r = conn.execute("SELECT SUM(cost_usd) FROM model_usage"
                             " WHERE project_id = ?", (project_id,)).fetchone()
            spent = float(r[0] or 0.0)
            cost_drag = min(10.0, spent)  # $10+ spend drags up to 10 pts
        except sqlite3.Error:
            pass

    weights = {"success": 30.0, "test_pass": 20.0, "eval": 15.0,
               "findings": 15.0, "reliability": 12.0, "governance": 8.0}
    total = sum(comps[k] * w for k, w in weights.items())
    total -= comps.get("_lat_penalty", 0.0) + cost_drag
    pts = int(max(0, min(100, round(total))))
    detail = {k: round(v, 3) for k, v in comps.items() if not k.startswith("_")}
    detail["cost_drag"] = round(cost_drag, 2)
    return {"agent": agent, "score": pts,
            "components": detail,
            "signals": {"findings_open": findings, "rollbacks": rollbacks,
                        "rejections": rejections}}


def store(conn: sqlite3.Connection, org_id: str, agent: str,
          quality: dict[str, Any], window: str = "30d") -> dict[str, Any]:
    """Persist a quality snapshot in ``quality_scores``. Returns the row."""
    _ensure(conn)
    row = {"id": uuid.uuid4().hex, "org_id": org_id, "agent": agent,
           "window": window,
           "score_json": json.dumps(quality, default=str)[:20000],
           "created_at": _now()}
    conn.execute(
        "INSERT INTO quality_scores(id, org_id, agent, window, score_json,"
        " created_at) VALUES (?, ?, ?, ?, ?, ?)",
        tuple(row[k] for k in ("id", "org_id", "agent", "window",
                               "score_json", "created_at")),
    )
    return row


def latest(conn: sqlite3.Connection, agent: str) -> dict[str, Any] | None:
    _ensure(conn)
    r = conn.execute("SELECT * FROM quality_scores WHERE agent = ?"
                     " ORDER BY created_at DESC LIMIT 1", (agent,)).fetchone()
    if r is None:
        return None
    row = dict(r) if isinstance(r, dict) else {k: r[k] for k in r.keys()}
    try:
        row["quality"] = json.loads(row.get("score_json") or "{}")
    except (ValueError, TypeError):
        row["quality"] = {}
    return row


def save_regression(conn: sqlite3.Connection, org_id: str, agent: str,
                    prompt: str, model: str, task: str, expected: str,
                    actual: str, score_value: float) -> dict[str, Any]:
    """Store one agent regression case. Returns the row."""
    _ensure(conn)
    row = {"id": uuid.uuid4().hex, "org_id": org_id, "agent": agent,
           "prompt": str(prompt or "")[:4000], "model": str(model or "")[:120],
           "task": str(task or "")[:2000],
           "expected": str(expected or "")[:4000],
           "actual": str(actual or "")[:4000],
           "score": float(score_value), "created_at": _now()}
    conn.execute(
        "INSERT INTO quality_regressions(id, org_id, agent, prompt, model,"
        " task, expected, actual, score, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        tuple(row[k] for k in ("id", "org_id", "agent", "prompt", "model",
                               "task", "expected", "actual", "score",
                               "created_at")),
    )
    return row
