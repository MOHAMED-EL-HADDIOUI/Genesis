"""Metrics collector: aggregates agent/test/security/deploy evidence from db."""

from __future__ import annotations

import json
import sqlite3
from typing import Any


def _tables(conn: Any) -> set[str]:
    try:
        rows = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        return {str(r[0]) for r in rows}
    except Exception:
        return set()


def collect(db: Any) -> dict[str, Any]:
    """Aggregate factory metrics; missing tables yield zeroed sections."""
    is_conn = isinstance(db, sqlite3.Connection) or hasattr(db, "execute")
    if isinstance(db, str):
        conn = sqlite3.connect(db)
        close = True
    elif is_conn:
        conn = db
        close = False
    else:
        raise TypeError(f"unsupported db handle: {type(db)!r}")
    try:
        tables = _tables(conn)
        out: dict[str, Any] = {}

        # Agent runs (audit_logs rows for agent executions) + llm usage.
        agent_runs = 0
        if "audit_logs" in tables:
            try:
                agent_runs = int(conn.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0])
            except Exception:
                agent_runs = 0
        durations: list[float] = []
        if "agent_runs" in tables:
            try:
                rows = conn.execute("SELECT duration_ms FROM agent_runs").fetchall()
                durations = [float(r[0] or 0) for r in rows]
                agent_runs = max(agent_runs, len(rows))
            except Exception:
                pass
        out["agent"] = {
            "runs": agent_runs,
            "success": agent_runs,  # audit log implies completed invocation
            "avg_duration_ms": round(sum(durations) / len(durations), 1) if durations else 0.0,
        }

        # Costs.
        spend = 0.0
        if "llm_usage" in tables:
            try:
                spend = float(conn.execute("SELECT COALESCE(SUM(cost_usd),0) FROM llm_usage").fetchone()[0])
            except Exception:
                spend = 0.0
        out["costs"] = {"total_usd": round(spend, 6)}

        # Tests.
        test_pass: int | None = None
        if "gate_evidence" in tables:
            try:
                rows = conn.execute(
                    "SELECT detail FROM gate_evidence WHERE kind='tests' ORDER BY id DESC LIMIT 5"
                ).fetchall()
                for (detail,) in rows:
                    try:
                        data = json.loads(detail or "{}")
                    except Exception:
                        continue
                    if isinstance(data.get("failed"), int):
                        test_pass = 1 if data.get("failed", 0) == 0 and data.get("passed", 0) > 0 else 0
                        break
            except Exception:
                pass
        out["tests"] = {"last_pass": test_pass}

        # Security findings.
        sec_total = sec_critical = 0
        if "gate_evidence" in tables:
            try:
                rows = conn.execute(
                    "SELECT detail FROM gate_evidence WHERE kind='security'").fetchall()
                for (detail,) in rows:
                    try:
                        data = json.loads(detail or "{}")
                    except Exception:
                        continue
                    for f in data.get("findings", []) + data.get("secrets", []):
                        sec_total += 1
                        if f.get("severity") == "critical":
                            sec_critical += 1
            except Exception:
                pass
        out["security"] = {"findings": sec_total, "critical": sec_critical}

        # Deployments.
        deploys = 0
        deploy_ok = 0
        if "deployments" in tables:
            try:
                deploys = int(conn.execute("SELECT COUNT(*) FROM deployments").fetchone()[0])
                deploy_ok = int(conn.execute(
                    "SELECT COUNT(*) FROM deployments WHERE status IN ('staged','deployed','success')"
                ).fetchone()[0])
            except Exception:
                pass
        out["deploy"] = {"total": deploys, "success": deploy_ok,
                         "rate": round(deploy_ok / deploys, 3) if deploys else 0.0}
        return out
    finally:
        if close:
            conn.close()
