"""Releases with semver bumps + 10-key evidence + eval scorecard. Stdlib only."""

from __future__ import annotations

import json
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any

EVIDENCE_KEYS = ("version", "changelog", "artifacts", "sbom", "hashes",
                 "deployments", "health", "approvals", "rollback",
                 "scorecard")

SCORECARD_KEYS = ("requirements", "architecture", "code", "test",
                  "security", "performance", "deploy_reliability",
                  "cost", "time", "intervention")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _ensure(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS releases ("
        " id TEXT PRIMARY KEY, org_id TEXT NOT NULL,"
        " project_id TEXT NOT NULL DEFAULT '', version TEXT NOT NULL DEFAULT 'v0.0.0',"
        " changelog TEXT NOT NULL DEFAULT '', evidence_json TEXT NOT NULL DEFAULT '{}',"
        " status TEXT NOT NULL DEFAULT 'draft', created_at TEXT NOT NULL)"
    )


def _row(d: Any) -> dict[str, Any]:
    return dict(d) if isinstance(d, dict) else {k: d[k] for k in d.keys()}


def _tables(conn: sqlite3.Connection) -> set[str]:
    try:
        return {str(r[0]) for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()}
    except sqlite3.Error:
        return set()


def bump_version(current: str, bump: str = "patch") -> str:
    """Semver-bump ``current`` (``v1.2.3``). ``bump``: major|minor|patch."""
    m = re.match(r"^v?(\d+)\.(\d+)\.(\d+)", str(current or "").strip())
    major, minor, patch = (int(g) for g in m.groups()) if m else (0, 0, 0)
    bump = str(bump or "patch").lower()
    if bump == "major":
        major, minor, patch = major + 1, 0, 0
    elif bump == "minor":
        minor, patch = minor + 1, 0
    else:
        patch += 1
    return f"v{major}.{minor}.{patch}"


def build_changelog(commits: list[Any] | None = None,
                    issues: list[Any] | None = None) -> str:
    """Render a changelog from commit subjects + closed issue titles."""
    lines = ["# Changelog", ""]
    subs = [str(c.get("subject") if isinstance(c, dict) else c).strip()
            for c in (commits or [])]
    subs = [s for s in subs if s]
    if subs:
        lines += ["## Commits", ""] + [f"- {s}" for s in subs] + [""]
    titles = [str(i.get("title") if isinstance(i, dict) else i).strip()
              for i in (issues or [])]
    titles = [t for t in titles if t]
    if titles:
        lines += ["## Closed issues", ""] + [f"- {t}" for t in titles] + [""]
    if len(lines) == 2:
        lines += ["- No notable changes.", ""]
    return "\n".join(lines)


def scorecard(conn: sqlite3.Connection, project_id: str) -> dict[str, Any]:
    """10-dimension eval scorecard, mostly computed from existing tables."""
    have = _tables(conn)

    def cnt(sql: str, args: tuple = ()) -> int:
        try:
            r = conn.execute(sql, args).fetchone()
            return int(r[0]) if r and r[0] is not None else 0
        except sqlite3.Error:
            return 0

    def ratio(ok: int, tot: int) -> float:
        return round(ok / tot, 3) if tot else 0.5

    out: dict[str, float] = {}
    # requirements: decided/total decisions
    if "decisions" in have:
        tot = cnt("SELECT COUNT(*) FROM decisions WHERE project_id = ?",
                  (project_id,))
        okd = cnt("SELECT COUNT(*) FROM decisions WHERE project_id = ?"
                  " AND status = 'decided'", (project_id,))
        out["requirements"] = ratio(okd, tot) * 100
    else:
        out["requirements"] = 50.0
    # architecture: adrs present?
    if "adrs" in have:
        out["architecture"] = 100.0 if cnt(
            "SELECT COUNT(*) FROM adrs WHERE project_id = ?",
            (project_id,)) else 40.0
    else:
        out["architecture"] = 50.0
    # code: files present?
    if "files" in have:
        out["code"] = 100.0 if cnt(
            "SELECT COUNT(*) FROM files WHERE project_id = ?",
            (project_id,)) else 30.0
    else:
        out["code"] = 50.0
    # test: pass share of recent runs
    if "test_runs" in have:
        try:
            rows = conn.execute("SELECT passed, failed FROM test_runs"
                                " WHERE project_id = ? ORDER BY created_at DESC"
                                " LIMIT 20", (project_id,)).fetchall()
            p = sum(int(r[0] or 0) for r in rows)
            f = sum(int(r[1] or 0) for r in rows)
            out["test"] = ratio(p, p + f) * 100
        except sqlite3.Error:
            out["test"] = 50.0
    else:
        out["test"] = 50.0
    # security: fewer open critical/high findings = better
    if "issues" in have:
        bad = cnt("SELECT COUNT(*) FROM issues WHERE project_id = ?"
                  " AND status != 'resolved'"
                  " AND severity IN ('critical','high')", (project_id,))
        out["security"] = max(0.0, 100.0 - bad * 20.0)
    else:
        out["security"] = 50.0
    # performance: any perf signal? neutral without data
    out["performance"] = 50.0
    # deploy_reliability: healthy share
    if "deployments" in have:
        tot = cnt("SELECT COUNT(*) FROM deployments WHERE project_id = ?",
                  (project_id,))
        bad_d = cnt("SELECT COUNT(*) FROM deployments WHERE project_id = ?"
                    " AND status IN ('failed','rolled_back')", (project_id,))
        out["deploy_reliability"] = (100.0 * (tot - bad_d) / tot) if tot else 50.0
    else:
        out["deploy_reliability"] = 50.0
    # cost: spend under budget?
    out["cost"] = 50.0
    if "model_usage" in have:
        try:
            r = conn.execute("SELECT SUM(cost_usd) FROM model_usage"
                             " WHERE project_id = ?", (project_id,)).fetchone()
            spent = float((r[0] if r else 0) or 0.0)
            out["cost"] = max(0.0, 100.0 - spent * 5.0)
        except sqlite3.Error:
            pass
    # time: recent activity?
    out["time"] = 50.0
    if "audit_logs" in have:
        out["time"] = 80.0 if cnt(
            "SELECT COUNT(*) FROM audit_logs WHERE meta_json LIKE ?",
            (f"%{project_id}%",)) else 40.0
    # intervention: fewer approvals/rejections = more autonomous
    if "approvals" in have:
        rej = cnt("SELECT COUNT(*) FROM approvals WHERE project_id = ?"
                  " AND decision = 'rejected'", (project_id,))
        out["intervention"] = max(0.0, 100.0 - rej * 25.0)
    else:
        out["intervention"] = 50.0
    dims = {k: round(float(out.get(k, 50.0)), 1) for k in SCORECARD_KEYS}
    dims_overall = round(sum(dims.values()) / len(dims), 1)
    return {"dimensions": dims, "overall": dims_overall,
            "project_id": project_id}


def report_markdown(project_name: str, version: str,
                    card: dict[str, Any]) -> str:
    """Render the scorecard as markdown."""
    dims = (card or {}).get("dimensions", {})
    lines = [f"# Eval Scorecard — {project_name} {version}", "",
             f"Overall: **{(card or {}).get('overall', 0)} / 100**", "",
             "| Dimension | Score |", "| --- | --- |"]
    for key in SCORECARD_KEYS:
        lines.append(f"| {key} | {dims.get(key, 0)} |")
    lines += ["", "_Computed from existing Genesis tables; 50 = no signal._", ""]
    return "\n".join(lines)


def _collect_evidence(conn: sqlite3.Connection, org_id: str,
                      project_id: str, version: str,
                      changelog: str) -> dict[str, Any]:
    have = _tables(conn)

    def items(sql: str, args: tuple, limit: int = 20) -> list[dict[str, Any]]:
        try:
            rows = conn.execute(sql, args).fetchall()
            return [(_row(r)) for r in rows[:limit]]
        except sqlite3.Error:
            return []

    artifacts = items("SELECT * FROM artifacts WHERE project_id = ?"
                      " ORDER BY created_at DESC LIMIT 20", (project_id,))
    sbom_doc: dict[str, Any] = {}
    if "sboms" in have:
        rows = items("SELECT * FROM sboms WHERE project_id = ?"
                     " ORDER BY created_at DESC LIMIT 1", (project_id,))
        if rows:
            try:
                sbom_doc = json.loads(rows[0].get("doc_json") or "{}")
            except (ValueError, TypeError):
                sbom_doc = {}
    deployments = items("SELECT * FROM deployments WHERE project_id = ?"
                        " ORDER BY created_at DESC LIMIT 20", (project_id,))
    builds = items("SELECT * FROM builds WHERE project_id = ?"
                   " ORDER BY created_at DESC LIMIT 20", (project_id,)) if "builds" in have else []
    hashes = {
        "artifacts": [a.get("sha256") for a in artifacts if a.get("sha256")],
        "builds": [b.get("artifact_hash") for b in builds if b.get("artifact_hash")],
    }
    health = {
        "deployments_healthy": sum(1 for d in deployments
                                   if str(d.get("status")) in ("healthy", "live")),
        "deployments_total": len(deployments),
        "open_incidents": 0,
    }
    if "incidents" in have:
        try:
            r = conn.execute("SELECT COUNT(*) FROM incidents WHERE project_id = ?"
                             " AND status != 'resolved'", (project_id,)).fetchone()
            health["open_incidents"] = int(r[0] or 0) if r else 0
        except sqlite3.Error:
            pass
    approvals = items("SELECT * FROM approvals WHERE project_id = ?"
                      " ORDER BY created_at DESC LIMIT 20", (project_id,)) if "approvals" in have else []
    rollback = {
        "rolled_back": [d.get("id") for d in deployments
                        if str(d.get("status")) == "rolled_back"],
        "strategy": "redeploy previous healthy deployment",
    }
    card = scorecard(conn, project_id)
    return {"version": version, "changelog": changelog,
            "artifacts": artifacts, "sbom": sbom_doc, "hashes": hashes,
            "deployments": deployments, "health": health,
            "approvals": approvals, "rollback": rollback,
            "scorecard": card}


def create_release(conn: sqlite3.Connection, org_id: str, project_id: str,
                   version: str, changelog: str = "") -> dict[str, Any]:
    """Create a draft release with full evidence snapshot. Returns the row."""
    _ensure(conn)
    evidence = _collect_evidence(conn, org_id, project_id, version, changelog)
    row = {"id": uuid.uuid4().hex, "org_id": org_id,
           "project_id": project_id, "version": str(version)[:60],
           "changelog": str(changelog or "")[:20000],
           "evidence_json": json.dumps(evidence, default=str)[:200000],
           "status": "draft", "created_at": _now()}
    conn.execute(
        "INSERT INTO releases(id, org_id, project_id, version, changelog,"
        " evidence_json, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        tuple(row[k] for k in ("id", "org_id", "project_id", "version",
                               "changelog", "evidence_json", "status",
                               "created_at")),
    )
    return row


def publish(conn: sqlite3.Connection,
            release_id: str) -> dict[str, Any] | None:
    """Flip a release draft → published. Returns the row or None."""
    _ensure(conn)
    conn.execute("UPDATE releases SET status = 'published' WHERE id = ?"
                 " AND status = 'draft'", (release_id,))
    r = conn.execute("SELECT * FROM releases WHERE id = ?",
                     (release_id,)).fetchone()
    return _row(r) if r else None


def get(conn: sqlite3.Connection,
        release_id: str) -> dict[str, Any] | None:
    _ensure(conn)
    r = conn.execute("SELECT * FROM releases WHERE id = ?",
                     (release_id,)).fetchone()
    return _row(r) if r else None


def evidence_of(row: dict[str, Any]) -> dict[str, Any]:
    """Parse + complete the evidence doc (guarantees all 10 keys)."""
    try:
        ev = json.loads((row or {}).get("evidence_json") or "{}")
    except (ValueError, TypeError):
        ev = {}
    if not isinstance(ev, dict):
        ev = {}
    for key in EVIDENCE_KEYS:
        ev.setdefault(key, {} if key in ("sbom", "hashes", "health",
                                         "rollback", "scorecard") else [])
    ev.setdefault("version", row.get("version") or "")
    ev.setdefault("changelog", row.get("changelog") or "")
    return ev
