"""Unified vulnerability findings (SECURITY-V2).

Merges three finding streams — static-scanner findings, dependency-audit
entries, and secret-scan hits — into one :class:`Finding` model, persists
them as ``issues`` rows (using the migration-003 columns
``confidence``/``evidence``/``cve``/``remediation``), and gates releases
with :func:`policy_check`.

Stdlib only. DB helpers take a ``sqlite3`` connection and create the
columns/tables they need idempotently, so this module is usable without
the API server (unit tests use ``:memory:`` databases).
"""

from __future__ import annotations

import sqlite3
from dataclasses import asdict, dataclass, field
from typing import Any

SEVERITIES = ("critical", "high", "medium", "low", "info")

#: Statuses a vuln finding may carry. ``open`` is the initial state;
#: ``fixed``/``false_positive``/``suppressed`` are terminal (stamp
#: ``resolved_at``). ``accepted`` means risk-accepted but still tracked.
VALID_STATUSES = ("open", "accepted", "fixed", "false_positive", "suppressed")
TERMINAL_STATUSES = ("fixed", "false_positive", "suppressed")


@dataclass
class Finding:
    """One normalized vulnerability finding."""

    severity: str = "medium"
    source: str = "system"
    confidence: float = 0.0
    evidence: str = ""
    artifact: str = ""
    cve: str = ""
    remediation: str = ""
    status: str = "open"
    # -- extras (titles/messages help humans; not part of the core model) --
    title: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _sev(value: Any, default: str = "medium") -> str:
    v = str(value or default).strip().lower()
    return v if v in SEVERITIES else default


def _num(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------------------
# unification
# ---------------------------------------------------------------------------

def unify(
    scanner_findings: list[dict[str, Any]] | None = None,
    dep_audit: list[dict[str, Any]] | None = None,
    secret_hits: list[Any] | None = None,
) -> list[Finding]:
    """Normalize the three finding streams into :class:`Finding` objects.

    - ``scanner_findings``: dicts from ``packages.security.scanner``
      (``category``/``severity``/``file``/``line``/``message``/
      ``evidence``/``recommendation`` …).
    - ``dep_audit``: dependency entries
      (``name``/``version``/``severity``/``cve``/``advisory`` …).
    - ``secret_hits``: secret-scan dicts (or plain strings).
    """
    out: list[Finding] = []
    for f in scanner_findings or []:
        if not isinstance(f, dict):
            continue
        loc = str(f.get("file") or f.get("artifact") or "")
        line = f.get("line")
        artifact = f"{loc}:{line}" if line and loc else loc
        out.append(Finding(
            severity=_sev(f.get("severity")),
            source=str(f.get("category") or f.get("source") or "sast"),
            confidence=_num(f.get("confidence"), 0.7),
            evidence=str(f.get("evidence") or f.get("text") or f.get("message") or "")[:500],
            artifact=artifact[:300],
            cve=str(f.get("cve") or "")[:100],
            remediation=str(f.get("recommendation") or f.get("remediation") or "")[:500],
            status="open",
            title=str(f.get("message") or f.get("rule") or "scanner finding")[:300],
        ))
    for d in dep_audit or []:
        if not isinstance(d, dict):
            continue
        name = str(d.get("name") or "unknown")
        ver = str(d.get("version") or "unknown")
        out.append(Finding(
            severity=_sev(d.get("severity"), "high"),
            source="dependency",
            confidence=_num(d.get("confidence"), 0.6),
            evidence=str(d.get("advisory") or d.get("evidence") or "")[:500],
            artifact=f"{name}@{ver}"[:300],
            cve=str(d.get("cve") or "")[:100],
            remediation=str(d.get("remediation") or f"Upgrade {name}")[:500],
            status="open",
            title=f"Vulnerable dependency: {name}@{ver}"[:300],
        ))
    for h in secret_hits or []:
        if isinstance(h, str):
            h = {"evidence": h, "message": "possible hardcoded secret"}
        if not isinstance(h, dict):
            continue
        loc = str(h.get("file") or h.get("artifact") or "")
        line = h.get("line")
        artifact = f"{loc}:{line}" if line and loc else loc
        out.append(Finding(
            severity="critical",
            source="secret-scan",
            confidence=_num(h.get("confidence"), 0.9),
            evidence=str(h.get("evidence") or h.get("text") or h.get("message") or "")[:500],
            artifact=artifact[:300],
            cve="",
            remediation="Remove the secret, rotate it, and move it to a secret manager.",
            status="open",
            title=str(h.get("message") or "possible hardcoded secret")[:300],
        ))
    return out


# ---------------------------------------------------------------------------
# policy gate
# ---------------------------------------------------------------------------

def policy_check(
    findings: list[Finding],
    policy: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Gate ``findings`` against ``policy``.

    ``policy`` honours ``block_on_critical`` (default True) and
    ``block_on_high`` (default False). Returns
    ``{"pass": bool, "violations": [finding dicts]}``.
    """
    policy = policy or {}
    block_crit = bool(policy.get("block_on_critical", True))
    block_high = bool(policy.get("block_on_high", False))
    violations = [
        f.to_dict() for f in findings
        if (block_crit and f.severity == "critical")
        or (block_high and f.severity == "high")
    ]
    return {"pass": not violations, "violations": violations}


# ---------------------------------------------------------------------------
# persistence (issues rows)
# ---------------------------------------------------------------------------

_ISSUE_NEW_COLS = (
    ("confidence", "REAL NOT NULL DEFAULT 0"),
    ("evidence", "TEXT NOT NULL DEFAULT ''"),
    ("cve", "TEXT NOT NULL DEFAULT ''"),
    ("remediation", "TEXT NOT NULL DEFAULT ''"),
)


def _ensure_issue_cols(conn: sqlite3.Connection) -> None:
    existing = {row[1] for row in conn.execute("PRAGMA table_info(issues)").fetchall()}
    if not existing:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS issues ("
            " id TEXT PRIMARY KEY, org_id TEXT NOT NULL,"
            " project_id TEXT, severity TEXT NOT NULL DEFAULT 'medium',"
            " title TEXT NOT NULL, body TEXT NOT NULL DEFAULT '',"
            " status TEXT NOT NULL DEFAULT 'open', source TEXT NOT NULL DEFAULT 'system',"
            " created_at TEXT NOT NULL, resolved_at TEXT,"
            " confidence REAL NOT NULL DEFAULT 0, evidence TEXT NOT NULL DEFAULT '',"
            " cve TEXT NOT NULL DEFAULT '', remediation TEXT NOT NULL DEFAULT '')"
        )
        return
    for name, ddl in _ISSUE_NEW_COLS:
        if name not in existing:
            try:
                conn.execute(f"ALTER TABLE issues ADD COLUMN {name} {ddl}")
            except sqlite3.Error:
                pass


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _gen_id() -> str:
    import uuid

    return uuid.uuid4().hex


def save_finding(
    conn: sqlite3.Connection,
    org_id: str,
    project_id: str,
    finding: Finding,
) -> str:
    """Persist ``finding`` as an ``issues`` row. Returns the issue id."""
    _ensure_issue_cols(conn)
    iid = _gen_id()
    body = finding.evidence or finding.artifact
    conn.execute(
        "INSERT INTO issues(id, org_id, project_id, severity, title, body,"
        " status, source, created_at, confidence, evidence, cve, remediation)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (iid, org_id, project_id, _sev(finding.severity),
         finding.title or f"{finding.source}: {finding.severity} finding",
         body, "open", finding.source or "system", _now(),
         _num(finding.confidence), finding.evidence, finding.cve,
         finding.remediation),
    )
    return iid


def transition(conn: sqlite3.Connection, finding_id: str, status: str) -> dict[str, Any]:
    """Move issue ``finding_id`` to ``status`` (a vuln lifecycle status).

    Raises ``ValueError`` for unknown statuses and ``LookupError`` when the
    row does not exist. Terminal statuses stamp ``resolved_at``.
    """
    if status not in VALID_STATUSES:
        raise ValueError(f"status must be one of {list(VALID_STATUSES)}")
    _ensure_issue_cols(conn)
    row = conn.execute("SELECT * FROM issues WHERE id = ?", (finding_id,)).fetchone()
    if row is None:
        raise LookupError(f"finding {finding_id} not found")
    if status in TERMINAL_STATUSES:
        conn.execute(
            "UPDATE issues SET status = ?, resolved_at = ? WHERE id = ?",
            (status, _now(), finding_id),
        )
    else:
        conn.execute("UPDATE issues SET status = ? WHERE id = ?", (status, finding_id))
    updated = conn.execute("SELECT * FROM issues WHERE id = ?", (finding_id,)).fetchone()
    return issue_to_finding(dict(updated))


def issue_to_finding(row: dict[str, Any] | sqlite3.Row) -> dict[str, Any]:
    """Map an ``issues`` row to the vuln model (incl. the 003 fields)."""
    d = dict(row) if not isinstance(row, dict) else dict(row)
    return {
        "id": d.get("id", ""),
        "project_id": d.get("project_id", ""),
        "severity": d.get("severity", "medium"),
        "source": d.get("source", "system"),
        "confidence": _num(d.get("confidence")),
        "evidence": d.get("evidence") or "",
        "artifact": d.get("body") or "",
        "cve": d.get("cve") or "",
        "remediation": d.get("remediation") or "",
        "status": d.get("status", "open"),
        "title": d.get("title", ""),
        "created_at": d.get("created_at", ""),
    }


def issues_for_project(conn: sqlite3.Connection, project_id: str) -> list[dict[str, Any]]:
    """Return all ``issues`` rows for ``project_id`` mapped to vuln dicts."""
    _ensure_issue_cols(conn)
    rows = conn.execute(
        "SELECT * FROM issues WHERE project_id = ? ORDER BY created_at DESC",
        (project_id,),
    ).fetchall()
    return [issue_to_finding(dict(r)) for r in rows]
