"""Offline SQL migration analysis. Stdlib only."""

from __future__ import annotations

import re
from typing import Any

_STMT_SPLIT = re.compile(r";\s*(?:\n|$)")
_WS = re.compile(r"\s+")


def _normalize(sql: str) -> str:
    return _WS.sub(" ", str(sql or "")).strip()


def analyze_migration(sql_text: str) -> dict[str, Any]:
    """Analyze ``sql_text`` → ``{ops, dangers, reversible,
    test_plan, approval_required}``.

    Flags DROP / TRUNCATE / DELETE-without-WHERE / destructive ALTER
    (DROP COLUMN, type change) / unsafe casts / blocking ops.
    """
    raw = str(sql_text or "")
    stmts = [s.strip() for s in _STMT_SPLIT.split(raw) if s.strip()]
    ops: list[str] = []
    dangers: list[dict[str, str]] = []

    def danger(stmt: str, kind: str, detail: str) -> None:
        dangers.append({"statement": stmt[:300], "kind": kind,
                        "detail": detail})

    for stmt in stmts:
        up = stmt.upper()
        first = up.split(" ", 2)[:2]
        head = " ".join(first)
        ops.append(head if head else "UNKNOWN")
        if re.search(r"\bDROP\s+(TABLE|DATABASE|SCHEMA|INDEX|VIEW)\b", up):
            danger(stmt, "drop", "DROP removes schema/data; needs backup + review")
        if re.search(r"\bTRUNCATE\b", up):
            danger(stmt, "truncate", "TRUNCATE is non-transactional data loss on some engines")
        if re.search(r"^\s*DELETE\s+FROM\b", up) and "WHERE" not in up:
            danger(stmt, "unbounded-delete", "DELETE without WHERE removes all rows")
        if re.search(r"ALTER\s+TABLE.*DROP\s+COLUMN", up):
            danger(stmt, "drop-column", "ALTER TABLE … DROP COLUMN destroys stored data")
        if re.search(r"ALTER\s+(TABLE|COLUMN).*TYPE\b", up):
            danger(stmt, "type-change", "Column type change can fail or truncate values")
        if re.search(r"::\s*\w+|CAST\s*\(", up) and "ALTER" in up:
            danger(stmt, "unsafe-cast", "USING cast in ALTER may reject existing values")
        if re.search(r"ALTER\s+TABLE", up) and not any(
                d["statement"] == stmt[:300] for d in dangers):
            danger(stmt, "blocking", "ALTER TABLE can take blocking locks on large tables")
        if re.search(r"CREATE\s+(UNIQUE\s+)?INDEX(?!\s+CONCURRENTLY)", up):
            danger(stmt, "blocking", "Non-concurrent index build blocks writes")
        if re.search(r"VACUUM\s+FULL|CLUSTER\s+", up):
            danger(stmt, "blocking", "VACUUM FULL / CLUSTER rewrites the table with exclusive lock")

    destructive = any(d["kind"] in ("drop", "truncate", "unbounded-delete",
                                    "drop-column", "type-change",
                                    "unsafe-cast") for d in dangers)
    reversible = not destructive
    test_plan = [
        "dry-run migration on a staging copy",
        "snapshot/backup before apply",
        "verify rollback script restores prior schema",
        "run affected test suites post-apply",
    ]
    if destructive:
        test_plan.insert(0, "restore drill from backup covering dropped objects")
    return {"ops": ops, "dangers": dangers, "reversible": reversible,
            "test_plan": test_plan,
            "approval_required": bool(dangers),
            "statements": len(stmts), "normalized": _normalize(raw)[:2000]}
