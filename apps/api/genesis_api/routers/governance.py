"""Governance: policies, approvals, evals, budget, production promotion.

All endpoints are auth-required and tenant-scoped through the parent
project row (or the caller's org for ``/org/policies``). Mutations
write audit rows.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status

from genesis_api import db as dbmod
from genesis_api import events as eventbus
from genesis_api.security import assert_org_access, get_current_user, resolve_org_id

try:  # repo-root on sys.path (pytest / uvicorn from root)
    from packages.runtime import budget as _budgetmod
    from packages.runtime import policy as _policymod
except ImportError:  # packages/ dir on sys.path (apps/api server boot)
    from runtime import budget as _budgetmod  # type: ignore[no-redef]
    from runtime import policy as _policymod  # type: ignore[no-redef]

router = APIRouter(tags=["governance"])


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _audit(conn, org_id: str, actor_id: str, action: str, entity: str,
           entity_id: str, meta: dict[str, Any] | None = None) -> None:
    conn.execute(
        "INSERT INTO audit_logs(id, org_id, actor_id, action, entity, entity_id,"
        " meta_json, request_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            dbmod.gen_id(), org_id, actor_id, action, entity, entity_id,
            json.dumps(meta or {}, separators=(",", ":"), default=str), "",
            dbmod.now_iso(),
        ),
    )


def _scoped_project(conn, project_id: str, user: dict) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Project not found"},
        )
    project = dbmod.row_to_dict(row)
    assert_org_access(user, str(project["org_id"]))
    return project


def _ensure_governance_tables(conn) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS approvals ("
        " id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL DEFAULT '',"
        " kind TEXT NOT NULL DEFAULT 'general', title TEXT NOT NULL DEFAULT '',"
        " reason TEXT NOT NULL DEFAULT '', risk TEXT NOT NULL DEFAULT 'medium',"
        " diff_text TEXT NOT NULL DEFAULT '', evidence_json TEXT NOT NULL DEFAULT '{}',"
        " requested_by TEXT NOT NULL DEFAULT '', approver TEXT NOT NULL DEFAULT '',"
        " decision TEXT NOT NULL DEFAULT 'pending', decided_at TEXT NOT NULL DEFAULT '',"
        " created_at TEXT NOT NULL)"
    )
    try:
        from runtime.policy import _ensure_table as _ensure_policies  # type: ignore
    except ImportError:
        try:
            from packages.runtime.policy import _ensure_table as _ensure_policies  # type: ignore
        except ImportError:
            _ensure_policies = None  # type: ignore[assignment]
    if _ensure_policies is not None:
        _ensure_policies(conn)


def _approval_out(row: dict[str, Any]) -> dict[str, Any]:
    try:
        evidence = json.loads(row.get("evidence_json") or "{}")
    except (ValueError, TypeError):
        evidence = {}
    return {
        "id": row["id"],
        "project_id": row.get("project_id") or "",
        "kind": row.get("kind") or "general",
        "title": row.get("title") or "",
        "reason": row.get("reason") or "",
        "risk": row.get("risk") or "medium",
        "diff": row.get("diff_text") or "",
        "evidence": evidence if isinstance(evidence, dict) else {},
        "requested_by": row.get("requested_by") or "",
        "approver": row.get("approver") or "",
        "decision": row.get("decision") or "pending",
        "decided_at": row.get("decided_at") or "",
        "created_at": row.get("created_at") or "",
    }


def _matches_deployment(approval: dict[str, Any], deployment_id: str) -> bool:
    ev = approval.get("evidence")
    if isinstance(ev, dict):
        for key in ("deployment_id", "deployment", "id"):
            if str(ev.get(key) or "") == deployment_id:
                return True
    return str(approval.get("diff") or "") == deployment_id or deployment_id in json.dumps(
        approval.get("evidence") or {}, default=str
    )


# ---------------------------------------------------------------------------
# policies
# ---------------------------------------------------------------------------

@router.get("/api/v1/org/policies")
def list_org_policies(
    org_id: str | None = Query(default=None),
    user: dict = Depends(get_current_user),
):
    """List policies for the caller's org (seeds ``genesis-defaults``)."""
    scope = resolve_org_id(user, org_id)
    with dbmod.get_db() as conn:
        engine = _policymod.PolicyEngine(conn, scope)
        engine.ensure_defaults()
        items = _policymod.list_policies(conn, scope)
    return {"org_id": scope, "items": items, "total": len(items)}


@router.post("/api/v1/org/policies", status_code=status.HTTP_201_CREATED)
def create_org_policy(
    payload: dict = Body(default_factory=dict),
    user: dict = Depends(get_current_user),
):
    """Create an org policy (``{name, rules, enabled}``)."""
    name = str(payload.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=422, detail={"code": "name_required",
                                                     "message": "Policy name is required"})
    scope = resolve_org_id(user, payload.get("org_id"))
    rules = payload.get("rules") or payload.get("rules_json") or {}
    if isinstance(rules, str):
        try:
            rules = json.loads(rules)
        except ValueError:
            rules = {}
    with dbmod.get_db() as conn:
        try:
            item = _policymod.create_policy(conn, scope, name,
                                            rules if isinstance(rules, dict) else {},
                                            bool(payload.get("enabled", True)))
        except ValueError as exc:
            raise HTTPException(status_code=409, detail={"code": "policy_exists",
                                                         "message": str(exc)}) from exc
        _audit(conn, scope, str(user["id"]), "policy.create", "policy", str(item.get("id")),
               {"name": name})
    eventbus.publish(scope, "policy.created", {"name": name})
    return item


@router.put("/api/v1/org/policies/{name}")
def update_org_policy(
    name: str,
    payload: dict = Body(default_factory=dict),
    user: dict = Depends(get_current_user),
):
    """Patch an org policy's rules/enabled flag."""
    scope = resolve_org_id(user, payload.get("org_id"))
    rules = payload.get("rules", None)
    if isinstance(rules, str):
        try:
            rules = json.loads(rules)
        except ValueError:
            rules = None
    enabled = payload.get("enabled", None)
    with dbmod.get_db() as conn:
        try:
            item = _policymod.update_policy(conn, scope, name,
                                            rules if isinstance(rules, (dict, type(None))) else None,
                                            None if enabled is None else bool(enabled))
        except KeyError as exc:
            raise HTTPException(status_code=404, detail={"code": "not_found",
                                                         "message": str(exc)}) from exc
        _audit(conn, scope, str(user["id"]), "policy.update", "policy", str(item.get("id")),
               {"name": name})
    return item


@router.delete("/api/v1/org/policies/{name}", status_code=status.HTTP_204_NO_CONTENT)
def delete_org_policy(
    name: str,
    org_id: str | None = Query(default=None),
    user: dict = Depends(get_current_user),
):
    """Delete an org policy by name."""
    scope = resolve_org_id(user, org_id)
    with dbmod.get_db() as conn:
        try:
            _policymod.delete_policy(conn, scope, name)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail={"code": "not_found",
                                                         "message": str(exc)}) from exc
        _audit(conn, scope, str(user["id"]), "policy.delete", "policy", name, {"name": name})
    eventbus.publish(scope, "policy.deleted", {"name": name})
    return None


# ---------------------------------------------------------------------------
# approvals
# ---------------------------------------------------------------------------

@router.get("/api/v1/projects/{project_id}/approvals")
def list_approvals(project_id: str, user: dict = Depends(get_current_user)):
    """List approval requests for a project (newest first)."""
    with dbmod.get_db() as conn:
        _ensure_governance_tables(conn)
        _scoped_project(conn, project_id, user)
        rows = conn.execute(
            "SELECT * FROM approvals WHERE project_id = ? ORDER BY created_at DESC",
            (project_id,),
        ).fetchall()
        return {"items": [_approval_out(dbmod.row_to_dict(r)) for r in rows]}


@router.post("/api/v1/projects/{project_id}/approvals",
             status_code=status.HTTP_201_CREATED)
def request_approval(
    project_id: str,
    payload: dict = Body(default_factory=dict),
    user: dict = Depends(get_current_user),
):
    """Open an approval request (decision ``pending``)."""
    with dbmod.get_db() as conn:
        _ensure_governance_tables(conn)
        project = _scoped_project(conn, project_id, user)
        org_id = str(project["org_id"])
        aid = dbmod.gen_id()
        now = dbmod.now_iso()
        evidence = payload.get("evidence") or {}
        conn.execute(
            "INSERT INTO approvals(id, org_id, project_id, kind, title, reason, risk,"
            " diff_text, evidence_json, requested_by, approver, decision, decided_at, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', 'pending', '', ?)",
            (
                aid, org_id, project_id, str(payload.get("kind") or "general")[:120],
                str(payload.get("title") or "Approval request")[:300],
                str(payload.get("reason") or ""), str(payload.get("risk") or "medium")[:20],
                str(payload.get("diff") or payload.get("diff_text") or ""),
                json.dumps(evidence, separators=(",", ":"), default=str),
                str(user["id"]), now,
            ),
        )
        _audit(conn, org_id, str(user["id"]), "approval.request", "approval", aid,
               {"project_id": project_id, "kind": str(payload.get("kind") or "general")})
        row = dbmod.row_to_dict(
            conn.execute("SELECT * FROM approvals WHERE id = ?", (aid,)).fetchone()
        )
    eventbus.publish(org_id, "approval.requested",
                     {"project_id": project_id, "approval_id": aid})
    return _approval_out(row)


@router.post("/api/v1/projects/{project_id}/approvals/{approval_id}/decide")
def decide_approval(
    project_id: str,
    approval_id: str,
    payload: dict = Body(default_factory=dict),
    user: dict = Depends(get_current_user),
):
    """Approve or reject a pending request (audited, approver = caller)."""
    approve = bool(payload.get("approve", False))
    with dbmod.get_db() as conn:
        _ensure_governance_tables(conn)
        project = _scoped_project(conn, project_id, user)
        org_id = str(project["org_id"])
        row = conn.execute(
            "SELECT * FROM approvals WHERE id = ? AND project_id = ?",
            (approval_id, project_id),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail={"code": "not_found",
                                                         "message": "Approval not found"})
        now = dbmod.now_iso()
        decision = "approved" if approve else "rejected"
        conn.execute(
            "UPDATE approvals SET decision = ?, approver = ?, decided_at = ? WHERE id = ?",
            (decision, str(user["id"]), now, approval_id),
        )
        _audit(conn, org_id, str(user["id"]), f"approval.{decision}", "approval",
               approval_id, {"project_id": project_id})
        updated = dbmod.row_to_dict(
            conn.execute("SELECT * FROM approvals WHERE id = ?", (approval_id,)).fetchone()
        )
    eventbus.publish(org_id, f"approval.{decision}",
                     {"project_id": project_id, "approval_id": approval_id})
    return _approval_out(updated)


# ---------------------------------------------------------------------------
# evals + budget
# ---------------------------------------------------------------------------

@router.get("/api/v1/projects/{project_id}/evals")
def list_evals(
    project_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: dict = Depends(get_current_user),
):
    """List agent eval rows for a project (newest first)."""
    with dbmod.get_db() as conn:
        _scoped_project(conn, project_id, user)
        try:
            rows = conn.execute(
                "SELECT * FROM agent_evals WHERE project_id = ?"
                " ORDER BY created_at DESC LIMIT ? OFFSET ?",
                (project_id, int(limit), int(offset)),
            ).fetchall()
        except Exception:
            rows = []
        return {"items": [dbmod.row_to_dict(r) for r in rows]}


@router.get("/api/v1/projects/{project_id}/budget")
def project_budget(project_id: str, user: dict = Depends(get_current_user)):
    """Return ``{spent, limit, pct, state}`` for a project."""
    with dbmod.get_db() as conn:
        project = _scoped_project(conn, project_id, user)
        state = _budgetmod.check_budget(conn, str(project["org_id"]), project_id)
    return {"project_id": project_id, **state}


# ---------------------------------------------------------------------------
# promotion gate
# ---------------------------------------------------------------------------

@router.post("/api/v1/projects/{project_id}/promote",
             status_code=status.HTTP_201_CREATED)
def promote_deployment(
    project_id: str,
    payload: dict = Body(default_factory=dict),
    user: dict = Depends(get_current_user),
):
    """Promote a deployment; production requires an approved approval.

    Without an approved ``production-deployment`` approval referencing
    ``deployment_id`` this creates one and returns
    ``202 {approval_required: true}``. Otherwise a production deployment
    row is created on the healthy path.
    """
    deployment_id = str(payload.get("deployment_id") or payload.get("id") or "")
    target = str(payload.get("to") or payload.get("environment") or "production")
    if not deployment_id:
        raise HTTPException(status_code=422, detail={"code": "deployment_required",
                                                     "message": "deployment_id is required"})
    with dbmod.get_db() as conn:
        _ensure_governance_tables(conn)
        project = _scoped_project(conn, project_id, user)
        org_id = str(project["org_id"])
        src = conn.execute(
            "SELECT * FROM deployments WHERE id = ? AND project_id = ?",
            (deployment_id, project_id),
        ).fetchone()
        if src is None:
            raise HTTPException(status_code=404, detail={"code": "not_found",
                                                         "message": "Deployment not found"})
        source = dbmod.row_to_dict(src)

        if target != "production":
            did = dbmod.gen_id()
            now = dbmod.now_iso()
            conn.execute(
                "INSERT INTO deployments(id, org_id, project_id, environment, status, version,"
                " url, commit_sha, created_by, created_at, finished_at)"
                " VALUES (?, ?, ?, ?, 'healthy', ?, '', '', ?, ?, ?)",
                (did, org_id, project_id, target, str(source.get("version") or "v0.0.1"),
                 str(user["id"]), now, now),
            )
            _audit(conn, org_id, str(user["id"]), "deployment.promote", "deployment", did,
                   {"from": deployment_id, "to": target})
            row = dbmod.row_to_dict(
                conn.execute("SELECT * FROM deployments WHERE id = ?", (did,)).fetchone()
            )
            eventbus.publish(org_id, "deployment.promoted",
                             {"project_id": project_id, "deployment_id": did, "to": target})
            return {"id": did, "environment": target, "status": row.get("status"),
                    "version": row.get("version")}

        # production: require an approved approval referencing this deployment
        approvals = conn.execute(
            "SELECT * FROM approvals WHERE project_id = ? AND kind = 'production-deployment'"
            " AND decision = 'approved' ORDER BY created_at DESC",
            (project_id,),
        ).fetchall()
        approved = any(
            _matches_deployment(_approval_out(dbmod.row_to_dict(r)), deployment_id)
            for r in approvals
        )
        if not approved:
            aid = dbmod.gen_id()
            now = dbmod.now_iso()
            conn.execute(
                "INSERT INTO approvals(id, org_id, project_id, kind, title, reason, risk,"
                " diff_text, evidence_json, requested_by, approver, decision, decided_at, created_at)"
                " VALUES (?, ?, ?, 'production-deployment', ?, ?, 'high', ?, ?, ?, '', 'pending', '', ?)",
                (
                    aid, org_id, project_id,
                    f"Promote {deployment_id} to production",
                    "production promotion requires approval",
                    deployment_id,
                    json.dumps({"deployment_id": deployment_id, "to": "production"},
                               separators=(",", ":")),
                    str(user["id"]), now,
                ),
            )
            _audit(conn, org_id, str(user["id"]), "approval.request", "approval", aid,
                   {"project_id": project_id, "kind": "production-deployment"})
            eventbus.publish(org_id, "approval.requested",
                             {"project_id": project_id, "approval_id": aid})
            from fastapi.responses import JSONResponse

            return JSONResponse(
                status_code=status.HTTP_202_ACCEPTED,
                content={"approval_required": True, "approval_id": aid,
                         "deployment_id": deployment_id, "to": "production"},
            )

        did = dbmod.gen_id()
        now = dbmod.now_iso()
        cols = {r[1] for r in conn.execute("PRAGMA table_info(deployments)").fetchall()}
        if "strategy" not in cols:
            for col, ddl in (
                ("strategy", "TEXT NOT NULL DEFAULT 'rolling'"),
                ("traffic_pct", "INTEGER NOT NULL DEFAULT 100"),
                ("health_url", "TEXT NOT NULL DEFAULT ''"),
                ("promoted_from", "TEXT NOT NULL DEFAULT ''"),
            ):
                try:
                    conn.execute(f"ALTER TABLE deployments ADD COLUMN {col} {ddl}")
                except Exception:
                    pass
        conn.execute(
            "INSERT INTO deployments(id, org_id, project_id, environment, status, version,"
            " url, commit_sha, created_by, created_at, finished_at,"
            " strategy, traffic_pct, health_url, promoted_from)"
            " VALUES (?, ?, ?, 'production', 'healthy', ?, '', '', ?, ?, ?, 'rolling', 100, '', ?)",
            (did, org_id, project_id, str(source.get("version") or "v0.0.1"),
             str(user["id"]), now, now, deployment_id),
        )
        _audit(conn, org_id, str(user["id"]), "deployment.promote", "deployment", did,
               {"from": deployment_id, "to": "production", "approved": True})
        row = dbmod.row_to_dict(
            conn.execute("SELECT * FROM deployments WHERE id = ?", (did,)).fetchone()
        )
    eventbus.publish(org_id, "deployment.promoted",
                     {"project_id": project_id, "deployment_id": did, "to": "production"})
    return {"id": did, "environment": "production", "status": row.get("status"),
            "version": row.get("version")}
