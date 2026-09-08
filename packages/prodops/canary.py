"""Intelligent canary analysis over ``canary_checks``. Stdlib only.

Own code path: :func:`advance_canary` is called only from the prodops
router — ``routers/deploys.py`` behavior is untouched.
"""

from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any

STEPS = [10, 25, 50, 100]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _ensure(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS canary_checks ("
        " id TEXT PRIMARY KEY, deployment_id TEXT NOT NULL,"
        " step_pct INTEGER NOT NULL DEFAULT 10,"
        " error_rate REAL NOT NULL DEFAULT 0,"
        " latency_p95 REAL NOT NULL DEFAULT 0,"
        " verdict TEXT NOT NULL DEFAULT 'pass', created_at TEXT NOT NULL)"
    )
    try:
        conn.execute(
            "ALTER TABLE canary_checks ADD COLUMN metrics_json TEXT NOT NULL DEFAULT '{}'")
    except sqlite3.Error:
        pass


def _row(d: Any) -> dict[str, Any]:
    return dict(d) if isinstance(d, dict) else {k: d[k] for k in d.keys()}


def _cols(conn: sqlite3.Connection) -> set[str]:
    try:
        return {r[1] for r in conn.execute("PRAGMA table_info(canary_checks)").fetchall()}
    except sqlite3.Error:
        return set()


def plan(current_step: int = 0) -> list[int]:
    """Remaining steps after ``current_step``."""
    return [s for s in STEPS if s > int(current_step or 0)]


def baseline(conn: sqlite3.Connection,
             deployment_id: str) -> dict[str, Any] | None:
    """Earliest step-10 check = the baseline. None when absent."""
    _ensure(conn)
    r = conn.execute(
        "SELECT * FROM canary_checks WHERE deployment_id = ? AND step_pct = 10"
        " ORDER BY created_at ASC LIMIT 1", (deployment_id,)).fetchone()
    return _row(r) if r else None


def history(conn: sqlite3.Connection,
            deployment_id: str) -> list[dict[str, Any]]:
    _ensure(conn)
    rows = conn.execute(
        "SELECT * FROM canary_checks WHERE deployment_id = ?"
        " ORDER BY step_pct ASC, created_at ASC", (deployment_id,)).fetchall()
    return [_row(r) for r in rows]


def _num(metrics: dict[str, Any], *keys: str, default: float = 0.0) -> float:
    for key in keys:
        if key in metrics and metrics[key] is not None:
            try:
                return float(metrics[key])
            except (TypeError, ValueError):
                continue
    return default


def judge(metrics: dict[str, Any],
          base: dict[str, Any] | None) -> tuple[str, list[str]]:
    """Return (verdict, reasons) for ``metrics`` vs ``base`` (may be None)."""
    m = dict(metrics or {})
    reasons: list[str] = []
    health = str(m.get("health") or m.get("status") or "ok").lower()
    if health not in ("ok", "healthy", "pass", "passing", "200"):
        reasons.append(f"health check failed: {health}")
    err = _num(m, "error_rate", "errors", default=0.0)
    lat = _num(m, "latency_p95", "latency_p95_ms", "latency", default=0.0)
    if m.get("resource_anomaly") in (True, 1, "true", "yes"):
        reasons.append("resource anomaly flagged")
    for key in ("cpu", "cpu_pct", "memory", "memory_pct"):
        try:
            if key in m and float(m[key]) > 95:
                reasons.append(f"resource saturation: {key}={m[key]}")
        except (TypeError, ValueError):
            pass
    if base is not None:
        b_err = float(base.get("error_rate") or 0.0)
        b_lat = float(base.get("latency_p95") or 0.0)
        if err > b_err + 0.005 and (b_err <= 0 or err > b_err * 1.5):
            reasons.append(f"error rate regressed: {err} vs baseline {b_err}")
        if b_lat > 0 and lat > b_lat * 1.2 + 5:
            reasons.append(f"latency regressed: {lat}ms vs baseline {b_lat}ms")
        elif b_lat <= 0 and lat > 2000:
            reasons.append(f"latency excessive with no baseline: {lat}ms")
    else:
        if err > 0.05:
            reasons.append(f"error rate excessive without baseline: {err}")
    return ("abort" if reasons else "pass"), reasons


def record_check(conn: sqlite3.Connection, deployment_id: str, step: int,
                 metrics: dict[str, Any]) -> dict[str, Any]:
    """Persist one check and return ``{step, verdict, reasons}``.

    The step-10 check always becomes the baseline; later steps are judged
    against it (error increase / latency regression / health fail /
    resource anomaly → abort).
    """
    _ensure(conn)
    step = int(step or 10)
    base = baseline(conn, deployment_id) if step != 10 else None
    verdict, reasons = judge(dict(metrics or {}), base)
    row = {"id": uuid.uuid4().hex, "deployment_id": deployment_id,
           "step_pct": step,
           "error_rate": _num(dict(metrics or {}), "error_rate", "errors"),
           "latency_p95": _num(dict(metrics or {}), "latency_p95",
                               "latency_p95_ms", "latency"),
           "verdict": verdict, "created_at": _now()}
    cols = _cols(conn) | {"id", "deployment_id", "step_pct", "error_rate",
                          "latency_p95", "verdict", "created_at"}
    import json as _json
    names = ["id", "deployment_id", "step_pct", "error_rate",
             "latency_p95", "verdict", "created_at"]
    vals: list[Any] = [row[k] for k in names]
    if "metrics_json" in cols:
        names.append("metrics_json")
        try:
            vals.append(_json.dumps(dict(metrics or {}), default=str)[:8000])
        except (TypeError, ValueError):
            vals.append("{}")
    conn.execute(
        f"INSERT INTO canary_checks({', '.join(names)})"
        f" VALUES ({', '.join('?' * len(names))})", vals)
    return {"step": step, "verdict": verdict, "reasons": reasons,
            "check_id": row["id"]}


def advance_canary(conn: sqlite3.Connection, deployment_id: str,
                   metrics: dict[str, Any]) -> dict[str, Any]:
    """Record the next canary step for ``deployment_id``.

    Step 10 (or the first unrecorded step) is recorded; an ``abort``
    verdict stops the rollout, otherwise ``next_step`` points at the
    following entry of :data:`STEPS` (None = rollout complete).
    """
    _ensure(conn)
    done = [r["step_pct"] for r in history(conn, deployment_id)
            if r.get("verdict") == "pass"]
    nxt = next((s for s in STEPS if s not in done), None)
    if nxt is None:
        return {"step": None, "verdict": "complete", "reasons": [],
                "next_step": None, "done": True}
    out = record_check(conn, deployment_id, nxt, dict(metrics or {}))
    if out["verdict"] == "abort":
        out["next_step"] = None
        out["done"] = False
    else:
        following = [s for s in STEPS if s > nxt]
        out["next_step"] = following[0] if following else None
        out["done"] = out["next_step"] is None
    return out
