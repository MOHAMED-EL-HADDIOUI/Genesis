"""Quality-gate evaluation over a project dir + evidence tables in db."""

from __future__ import annotations

import os
import sqlite3
from typing import Any

GATE_SCHEMA = """
CREATE TABLE IF NOT EXISTS gate_evidence (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    passed INTEGER NOT NULL DEFAULT 0,
    detail TEXT NOT NULL DEFAULT '',
    ts TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS artifacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    path TEXT NOT NULL,
    sha256 TEXT NOT NULL DEFAULT '',
    size_bytes INTEGER NOT NULL DEFAULT 0,
    created_by TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS deployments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT NOT NULL,
    environment TEXT NOT NULL DEFAULT 'staging',
    version TEXT NOT NULL DEFAULT '0.1.0',
    status TEXT NOT NULL DEFAULT 'staged',
    manifest TEXT NOT NULL DEFAULT '{}'
);
"""


def _ensure_schema(conn: Any) -> None:
    try:
        if hasattr(conn, "executescript"):
            conn.executescript(GATE_SCHEMA)
        else:
            for stmt in GATE_SCHEMA.split(";"):
                if stmt.strip():
                    conn.execute(stmt)
    except Exception:
        pass


def _conn(db: Any) -> Any:
    if isinstance(db, sqlite3.Connection) or hasattr(db, "execute"):
        return db
    if isinstance(db, str):
        return sqlite3.connect(db)
    raise TypeError(f"unsupported db handle: {type(db)!r}")


def _evidence(conn: Any, project_id: str) -> dict[str, dict[str, Any]]:
    _ensure_schema(conn)
    out: dict[str, dict[str, Any]] = {}
    try:
        rows = conn.execute(
            "SELECT kind, passed, detail FROM gate_evidence WHERE project_id = ? ORDER BY id DESC",
            (project_id,),
        ).fetchall()
        for kind, passed, detail in rows:
            if kind not in out:
                out[kind] = {"passed": bool(passed), "detail": str(detail or "")}
    except Exception:
        pass
    return out


def _has_artifact(conn: Any, project_id: str, kind: str, name_part: str = "") -> bool:
    try:
        rows = conn.execute(
            "SELECT name, path FROM artifacts WHERE project_id = ? AND kind = ?",
            (project_id, kind),
        ).fetchall()
    except Exception:
        return False
    if not rows:
        return False
    if not name_part:
        return True
    part = name_part.lower()
    return any(part in str(n).lower() or part in str(p).lower() for n, p in rows)


def _count_findings(conn: Any, project_id: str, severity: str = "", category: str = "") -> int:
    try:
        rows = conn.execute(
            "SELECT detail FROM gate_evidence WHERE project_id = ? AND kind = 'security'",
            (project_id,),
        ).fetchall()
    except Exception:
        return 0
    import json as _json

    total = 0
    for (detail,) in rows:
        try:
            data = _json.loads(detail or "{}")
        except Exception:
            continue
        for f in data.get("findings", []) + data.get("secrets", []):
            if severity and f.get("severity") != severity:
                continue
            if category and f.get("category") != category:
                continue
            total += 1
    return total


def _coverage(conn: Any, project_id: str) -> float:
    import json as _json

    try:
        rows = conn.execute(
            "SELECT detail FROM gate_evidence WHERE project_id = ? AND kind = 'tests' ORDER BY id DESC LIMIT 1",
            (project_id,),
        ).fetchall()
    except Exception:
        return 0.0
    if not rows:
        return 0.0
    try:
        data = _json.loads(rows[0][0] or "{}")
    except Exception:
        return 0.0
    cov = data.get("coverage_pct", data.get("coverage", 0.0))
    try:
        return float(cov)
    except (TypeError, ValueError):
        return 0.0


def evaluate_gates(db: Any, project_id: str) -> dict[str, Any]:
    """Evaluate all gates; returns ``{passed, checks[]}``.

    Enforces: build ok, tests pass, security scanned, coverage>=70,
    critical==0, secrets==0, docs present, deploy manifest present.
    """
    conn = _conn(db)
    ev = _evidence(conn, project_id)
    checks: list[dict[str, Any]] = []

    def _check(name: str, ok: bool, detail: str, data: dict[str, Any] | None = None) -> None:
        checks.append({"name": name, "passed": bool(ok), "detail": detail, "data": data or {}})

    build = ev.get("build", {})
    _check("build", bool(build.get("passed")), build.get("detail") or "no build evidence",
           {"evidence": bool(build)})
    tests = ev.get("tests", {})
    _check("tests", bool(tests.get("passed")), tests.get("detail") or "no test evidence",
           {"evidence": bool(tests)})
    sec = ev.get("security", {})
    _check("security", bool(sec.get("passed")), sec.get("detail") or "no security evidence",
           {"evidence": bool(sec)})
    cov = _coverage(conn, project_id)
    _check("coverage", cov >= 70.0, f"coverage={cov:.1f}% (need >=70%)", {"coverage_pct": cov})
    crit = _count_findings(conn, project_id, severity="critical")
    _check("critical", crit == 0, f"critical findings={crit} (need 0)", {"count": crit})
    secrets = _count_findings(conn, project_id, category="secret")
    _check("secrets", secrets == 0, f"secret findings={secrets} (need 0)", {"count": secrets})
    docs_ok = _has_artifact(conn, project_id, "doc") or _has_artifact(conn, project_id, "docs")
    if not docs_ok:
        # Fall back to on-disk evidence via project path recorded in evidence.
        docs_ok = _has_artifact(conn, project_id, "code", "PRD") or _has_artifact(conn, project_id, "code", "README")
    _check("docs", docs_ok, "docs artifacts present" if docs_ok else "missing docs artifacts")
    deploy_ok = _has_artifact(conn, project_id, "deploy")
    if not deploy_ok:
        try:
            rows = conn.execute(
                "SELECT COUNT(*) FROM deployments WHERE project_id = ?", (project_id,)
            ).fetchone()
            deploy_ok = bool(rows and rows[0])
        except Exception:
            deploy_ok = False
    _check("deploy", deploy_ok, "deployment recorded" if deploy_ok else "no deployment record")

    # Also accept on-disk deploy manifest hint stored in evidence detail.
    if not deploy_ok and ev.get("deploy", {}).get("passed"):
        checks[-1] = {"name": "deploy", "passed": True,
                      "detail": ev["deploy"].get("detail", "deploy evidence present"), "data": {}}
        deploy_ok = True

    passed = all(c["passed"] for c in checks)
    _ = os.path.sep  # keep os import meaningful for future on-disk checks
    return {"project_id": project_id, "passed": passed, "checks": checks}
