"""Requirement traceability over the ``trace_links`` table.

Items link a requirement id to implementation artefacts::

    {req_id: "REQ-1", kind: "FILE", ref: "app.py", parent: "SPEC-1"}

Kinds are free-form; the answer helpers recognise ``SPEC``/``FILE``/
``IMPL``/``CODE`` (implementation), ``TEST`` (tests) and ``DEPLOY``
(deployments). Stdlib only; takes a ``sqlite3`` connection.
"""

from __future__ import annotations

import sqlite3
from typing import Any, Callable

IMPL_KINDS = ("SPEC", "FILE", "IMPL", "CODE")
TEST_KINDS = ("TEST",)
DEPLOY_KINDS = ("DEPLOY",)


def _gen_id() -> str:
    import uuid

    return uuid.uuid4().hex


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _ensure(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS trace_links ("
        " id TEXT PRIMARY KEY, org_id TEXT NOT NULL,"
        " project_id TEXT NOT NULL, req_id TEXT NOT NULL DEFAULT '',"
        " kind TEXT NOT NULL DEFAULT 'REQ', ref TEXT NOT NULL DEFAULT '',"
        " parent_ref TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL)"
    )


def seed_trace(
    conn: sqlite3.Connection,
    org: str,
    project: str,
    items: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Insert trace ``items`` ([{req_id, kind, ref, parent}]). Returns rows."""
    _ensure(conn)
    rows: list[dict[str, Any]] = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        row = {
            "id": _gen_id(),
            "org_id": org,
            "project_id": project,
            "req_id": str(item.get("req_id") or ""),
            "kind": str(item.get("kind") or "REQ"),
            "ref": str(item.get("ref") or ""),
            "parent_ref": str(item.get("parent") or item.get("parent_ref") or ""),
            "created_at": _now(),
        }
        if not row["req_id"] or not row["ref"]:
            continue
        conn.execute(
            "INSERT INTO trace_links(id, org_id, project_id, req_id, kind, ref,"
            " parent_ref, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (row["id"], row["org_id"], row["project_id"], row["req_id"],
             row["kind"], row["ref"], row["parent_ref"], row["created_at"]),
        )
        rows.append(row)
    return rows


def query(
    conn: sqlite3.Connection,
    project: str,
    req: str | None = None,
) -> dict[str, Any]:
    """Return the trace graph ``{nodes, edges}`` for ``project`` (opt ``req``)."""
    _ensure(conn)
    if req:
        rows = conn.execute(
            "SELECT req_id, kind, ref, parent_ref FROM trace_links"
            " WHERE project_id = ? AND req_id = ? ORDER BY created_at ASC",
            (project, req),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT req_id, kind, ref, parent_ref FROM trace_links"
            " WHERE project_id = ? ORDER BY created_at ASC",
            (project,),
        ).fetchall()
    nodes = [
        {"req_id": r[0], "kind": r[1], "ref": r[2], "parent": r[3]}
        for r in rows
    ]
    edges = [
        {"from": n["parent"], "to": n["ref"]}
        for n in nodes if n["parent"]
    ]
    return {"nodes": nodes, "edges": edges}


def answer_implementation(req: str, graph: dict[str, Any]) -> dict[str, Any]:
    """Refs answering 'how is ``req`` implemented?' (SPEC/FILE/IMPL kinds)."""
    nodes = (graph or {}).get("nodes", [])
    files = [n["ref"] for n in nodes
             if n.get("req_id") == req and str(n.get("kind") or "").upper() in IMPL_KINDS]
    return {"req": req, "files": files, "refs": files}


def answer_tests(req: str, graph: dict[str, Any]) -> dict[str, Any]:
    """Refs answering 'what tests cover ``req``?' (TEST kind)."""
    nodes = (graph or {}).get("nodes", [])
    tests = [n["ref"] for n in nodes
             if n.get("req_id") == req and str(n.get("kind") or "").upper() in TEST_KINDS]
    return {"req": req, "tests": tests}


def answer_deployment(
    req: str,
    deployments_lookup_fn: Callable[[str], Any],
    graph: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Answer 'where is ``req`` deployed?' via ``deployments_lookup_fn(req)``.

    Trace nodes of kind DEPLOY for ``req`` are attached as ``refs`` when a
    ``graph`` is supplied.
    """
    refs: list[str] = []
    if graph:
        refs = [n["ref"] for n in graph.get("nodes", [])
                if n.get("req_id") == req and str(n.get("kind") or "").upper() in DEPLOY_KINDS]
    return {"req": req, "deployment": deployments_lookup_fn(req), "refs": refs}
