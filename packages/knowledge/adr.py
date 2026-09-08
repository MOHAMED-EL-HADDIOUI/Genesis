"""Architecture Decision Records over the ``adrs`` table.

Stdlib only; takes a ``sqlite3`` connection.
"""

from __future__ import annotations

import sqlite3
from typing import Any


def _gen_id() -> str:
    import uuid

    return uuid.uuid4().hex


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _ensure(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS adrs ("
        " id TEXT PRIMARY KEY, org_id TEXT NOT NULL,"
        " project_id TEXT NOT NULL DEFAULT '', num TEXT NOT NULL DEFAULT '',"
        " title TEXT NOT NULL DEFAULT '', context TEXT NOT NULL DEFAULT '',"
        " decision TEXT NOT NULL DEFAULT '', alternatives TEXT NOT NULL DEFAULT '',"
        " reasoning TEXT NOT NULL DEFAULT '', consequences TEXT NOT NULL DEFAULT '',"
        " agent TEXT NOT NULL DEFAULT '', evidence TEXT NOT NULL DEFAULT '',"
        " created_at TEXT NOT NULL)"
    )


def write_adr(
    conn: sqlite3.Connection,
    org: str,
    project: str,
    num: str,
    title: str,
    context: str = "",
    decision: str = "",
    alternatives: str = "",
    reasoning: str = "",
    consequences: str = "",
    agent: str = "",
    evidence: str = "",
) -> dict[str, Any]:
    """Insert one ADR row. Returns the row as a dict."""
    _ensure(conn)
    if not str(num or "").strip():
        raise ValueError("num is required")
    if not str(title or "").strip():
        raise ValueError("title is required")
    row = {
        "id": _gen_id(), "org_id": org, "project_id": project,
        "num": str(num).strip(), "title": str(title).strip(),
        "context": str(context or ""), "decision": str(decision or ""),
        "alternatives": str(alternatives or ""), "reasoning": str(reasoning or ""),
        "consequences": str(consequences or ""), "agent": str(agent or ""),
        "evidence": str(evidence or ""), "created_at": _now(),
    }
    conn.execute(
        "INSERT INTO adrs(id, org_id, project_id, num, title, context, decision,"
        " alternatives, reasoning, consequences, agent, evidence, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        tuple(row[k] for k in ("id", "org_id", "project_id", "num", "title",
                               "context", "decision", "alternatives", "reasoning",
                               "consequences", "agent", "evidence", "created_at")),
    )
    return row


def list_adrs(conn: sqlite3.Connection, project: str) -> list[dict[str, Any]]:
    """List ADRs for ``project`` ordered by number."""
    _ensure(conn)
    rows = conn.execute(
        "SELECT * FROM adrs WHERE project_id = ? ORDER BY num ASC", (project,)
    ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        out.append(dict(r) if isinstance(r, dict) else {k: r[k] for k in r.keys()})
    return out


def render_markdown(adr: dict[str, Any]) -> str:
    """Render an ADR dict as markdown."""
    a = dict(adr or {})
    lines = [
        f"# ADR {a.get('num', '')}: {a.get('title', '')}",
        "",
        "## Context",
        "",
        str(a.get("context") or "_—_"),
        "",
        "## Decision",
        "",
        str(a.get("decision") or "_—_"),
        "",
        "## Alternatives",
        "",
        str(a.get("alternatives") or "_—_"),
        "",
        "## Reasoning",
        "",
        str(a.get("reasoning") or "_—_"),
        "",
        "## Consequences",
        "",
        str(a.get("consequences") or "_—_"),
        "",
        f"_Agent: {a.get('agent') or 'unknown'} · Evidence: {a.get('evidence') or '—'}_",
        "",
    ]
    return "\n".join(lines)


_DEFAULTS: tuple[tuple[str, str, str, str, str, str, str], ...] = (
    ("0001", "Use SQLite (WAL) as the system database",
     "Genesis needs a zero-ops, file-portable store for the foundation milestone.",
     "Use SQLite in WAL mode with foreign keys enforced; single-writer API access.",
     "Postgres / external RDBMS.",
     "Portability beats concurrency at this scale; WAL gives crash safety without a server.",
     "Backups are file copies; must revisit if multi-writer load appears.",
     "architecture-agent", "ARCHITECTURE.md + migration 001"),
    ("0002", "PBKDF2 password hashing with JWT access tokens",
     "Passwords must never be stored reversibly; sessions must be stateless.",
     "PBKDF2-HMAC-SHA256 (per-user salt, high iteration count) plus HS256 JWTs.",
     "bcrypt/argon2 native bindings; server-side sessions.",
     "Stdlib-only PBKDF2 avoids native deps; JWTs keep the API stateless.",
     "Rotate SECRET_KEY on suspicion of leak; short token lifetimes.",
     "security-agent", "genesis_api/security.py"),
)


def seed_default_adrs(conn: sqlite3.Connection, org: str, project: str) -> list[dict[str, Any]]:
    """Insert the 0001/0002 defaults when absent. Idempotent. Returns both rows."""
    _ensure(conn)
    existing = {r["num"] for r in list_adrs(conn, project)}
    for num, title, ctx, dec, alt, reason, consq, agent, evidence in _DEFAULTS:
        if num not in existing:
            write_adr(conn, org, project, num, title, ctx, dec, alt, reason, consq,
                      agent=agent, evidence=evidence)
    return [r for r in list_adrs(conn, project) if r["num"] in ("0001", "0002")]
