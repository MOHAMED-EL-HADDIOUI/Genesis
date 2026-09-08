"""Advanced deployment strategies: rolling, blue-green, and canary.

All endpoints are auth-required and tenant-scoped through the parent
project row. Promotion between steps is health-gated: each ``advance``
call probes the deployment's ``health_url`` (stdlib ``urllib``, 5s
timeout; an empty ``health_url`` counts as a pass). A failing probe
marks the deployment ``failed`` and immediately auto-rolls it back to
``rolled_back``.
"""

from __future__ import annotations

import json
import urllib.request
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, status

from genesis_api import db as dbmod
from genesis_api import events as eventbus
from genesis_api.security import assert_org_access, get_current_user

try:  # cost enforcement (v0.3 B2); absence degrades to unenforced
    from packages.runtime.budget import check_budget as _check_budget
except ImportError:
    try:
        from runtime.budget import check_budget as _check_budget  # type: ignore[no-redef]
    except ImportError:
        _check_budget = None  # type: ignore[assignment]


def _enforce_budget(conn, org_id: str, project_id: str) -> None:
    """Raise 402 when the org/project budget is exhausted (additive gate)."""
    if _check_budget is None:
        return
    try:
        state = _check_budget(conn, str(org_id), str(project_id))
    except Exception:
        return
    if state.get("state") == "blocked":
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail={"code": "budget_exceeded",
                    "message": f"Budget exceeded: spent ${state.get('spent', 0):.4f}"
                               f" of ${state.get('limit', 0):.4f}"},
        )

router = APIRouter(prefix="/api/v1/projects", tags=["deployments"])

_STRATEGIES = ("rolling", "blue-green", "canary")
_TERMINAL = ("healthy", "rolled_back", "failed")
_LIVE_STATUSES = ("healthy", "live")

_CANARY_STEPS = (10, 50, 100)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _ensure_deploy_columns(conn) -> None:
    """Add strategy-rollout columns when the 002 migration has not run yet."""
    existing = {row[1] for row in conn.execute("PRAGMA table_info(deployments)").fetchall()}
    defaults = (
        ("strategy", "TEXT NOT NULL DEFAULT 'rolling'"),
        ("traffic_pct", "INTEGER NOT NULL DEFAULT 100"),
        ("health_url", "TEXT NOT NULL DEFAULT ''"),
        ("promoted_from", "TEXT NOT NULL DEFAULT ''"),
    )
    for name, ddl in defaults:
        if name not in existing:
            conn.execute(f"ALTER TABLE deployments ADD COLUMN {name} {ddl}")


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


def _get_deployment(conn, project_id: str, dep_id: str) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM deployments WHERE id = ? AND project_id = ?",
        (dep_id, project_id),
    ).fetchone()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Deployment not found"},
        )
    return dbmod.row_to_dict(row)


def _deploy_out(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "project_id": row["project_id"],
        "environment": row.get("environment") or "staging",
        "strategy": row.get("strategy") or "rolling",
        "status": row.get("status") or "running",
        "traffic_pct": int(row.get("traffic_pct") if row.get("traffic_pct") is not None else 100),
        "version": row.get("version") or "v0.0.1",
        "url": row.get("url") or "",
        "health_url": row.get("health_url") or "",
        "promoted_from": row.get("promoted_from") or "",
        "created_at": row.get("created_at") or "",
    }


def _audit(
    conn,
    org_id: str,
    actor_id: str,
    action: str,
    entity_id: str,
    meta: dict[str, Any] | None = None,
) -> None:
    conn.execute(
        "INSERT INTO audit_logs(id, org_id, actor_id, action, entity, entity_id,"
        " meta_json, request_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            dbmod.gen_id(),
            org_id,
            actor_id,
            action,
            "deployment",
            entity_id,
            json.dumps(meta or {}, separators=(",", ":")),
            "",
            dbmod.now_iso(),
        ),
    )


def _check_health(health_url: str) -> bool:
    """Probe ``health_url``; empty URL counts as a pass."""
    url = (health_url or "").strip()
    if not url:
        return True
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=5) as resp:
            code = int(getattr(resp, "status", 200))
        return 200 <= code < 400
    except Exception:
        return False


def _finish_healthy(conn, dep: dict[str, Any]) -> dict[str, Any]:
    now = dbmod.now_iso()
    conn.execute(
        "UPDATE deployments SET status = 'healthy', finished_at = ? WHERE id = ?",
        (now, dep["id"]),
    )
    updated = _get_deployment(conn, dep["project_id"], dep["id"])
    _audit(conn, str(dep["org_id"]), str(dep.get("created_by") or ""),
           "deployment.advance", dep["id"],
           {"strategy": dep.get("strategy"), "to": "healthy"})
    eventbus.publish(str(dep["org_id"]), "deployment.completed",
                     {"project_id": dep["project_id"], "deployment_id": dep["id"]})
    return updated


def _auto_rollback(conn, dep: dict[str, Any], actor_id: str, reason: str) -> dict[str, Any]:
    now = dbmod.now_iso()
    conn.execute(
        "UPDATE deployments SET status = 'rolled_back', finished_at = ? WHERE id = ?",
        (now, dep["id"]),
    )
    updated = _get_deployment(conn, dep["project_id"], dep["id"])
    _audit(conn, str(dep["org_id"]), actor_id, "deployment.rollback", dep["id"],
           {"from": dep.get("status"), "reason": reason, "auto": True})
    eventbus.publish(str(dep["org_id"]), "deployment.rolled_back",
                     {"project_id": dep["project_id"], "deployment_id": dep["id"],
                      "reason": reason})
    return updated


# ---------------------------------------------------------------------------
# endpoints
# ---------------------------------------------------------------------------

@router.post("/{id}/deployments/advanced", status_code=status.HTTP_201_CREATED)
def create_advanced_deployment(
    id: str,
    payload: dict = Body(default_factory=dict),
    user: dict = Depends(get_current_user),
):
    """Create a strategy-driven deployment in ``running`` state."""
    strategy = str(payload.get("strategy") or "rolling")
    if strategy not in _STRATEGIES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "bad_strategy",
                    "message": f"strategy must be one of {sorted(_STRATEGIES)}"},
        )
    environment = str(payload.get("environment") or "staging")[:60]
    version = str(payload.get("version") or "v0.0.1")[:60]
    health_url = str(payload.get("health_url") or "")[:500]
    traffic = {"rolling": 100, "blue-green": 0, "canary": 10}[strategy]
    with dbmod.get_db() as conn:
        _ensure_deploy_columns(conn)
        project = _scoped_project(conn, id, user)
        org_id = str(project["org_id"])
        _enforce_budget(conn, org_id, id)
        prev = conn.execute(
            "SELECT id FROM deployments WHERE project_id = ? AND environment = ?"
            " AND status IN ('healthy', 'live') ORDER BY created_at DESC LIMIT 1",
            (id, environment),
        ).fetchone()
        promoted_from = str(prev["id"]) if prev else ""
        did = dbmod.gen_id()
        now = dbmod.now_iso()
        conn.execute(
            "INSERT INTO deployments(id, org_id, project_id, environment, status,"
            " version, url, commit_sha, created_by, created_at,"
            " strategy, traffic_pct, health_url, promoted_from)"
            " VALUES (?, ?, ?, ?, 'running', ?, '', '', ?, ?, ?, ?, ?, ?)",
            (did, org_id, id, environment, version, str(user["id"]), now,
             strategy, traffic, health_url, promoted_from),
        )
        _audit(conn, org_id, str(user["id"]), "deployment.create", did,
               {"project_id": id, "strategy": strategy, "environment": environment,
                "promoted_from": promoted_from})
        row = _get_deployment(conn, id, did)
    eventbus.publish(org_id, "deployment.created",
                     {"project_id": id, "deployment_id": did, "strategy": strategy})
    return _deploy_out(row)


@router.post("/{id}/deployments/{dep}/advance")
def advance_deployment(
    id: str,
    dep: str,
    user: dict = Depends(get_current_user),
):
    """Run the next promotion step, gated on the health check."""
    with dbmod.get_db() as conn:
        _ensure_deploy_columns(conn)
        project = _scoped_project(conn, id, user)
        org_id = str(project["org_id"])
        current = _get_deployment(conn, id, dep)
        if str(current.get("status")) in _TERMINAL or str(current.get("status")) == "superseded":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "terminal_state",
                        "message": f"Deployment is already {current.get('status')}"},
            )
        strategy = str(current.get("strategy") or "rolling")
        # --- health gate ----------------------------------------------------
        if not _check_health(str(current.get("health_url") or "")):
            conn.execute(
                "UPDATE deployments SET status = 'failed', finished_at = ? WHERE id = ?",
                (dbmod.now_iso(), current["id"]),
            )
            failed = _get_deployment(conn, id, dep)
            rolled = _auto_rollback(conn, failed, str(user["id"]), "health_check_failed")
            out = _deploy_out(rolled)
            out["rolled_back"] = True
            return out
        # --- promotion ------------------------------------------------------
        if strategy == "canary":
            traffic = int(current.get("traffic_pct") or 0)
            if traffic < 50:
                nxt = 50
            elif traffic < 100:
                nxt = 100
            else:
                finished = _finish_healthy(conn, current)
                return _deploy_out(finished)
            conn.execute(
                "UPDATE deployments SET traffic_pct = ? WHERE id = ?",
                (nxt, current["id"]),
            )
            _audit(conn, org_id, str(user["id"]), "deployment.advance", current["id"],
                   {"strategy": strategy, "traffic_pct": nxt})
            eventbus.publish(org_id, "deployment.advanced",
                             {"project_id": id, "deployment_id": current["id"],
                              "traffic_pct": nxt})
            return _deploy_out(_get_deployment(conn, id, dep))
        if strategy == "blue-green":
            conn.execute(
                "UPDATE deployments SET traffic_pct = 100 WHERE id = ?",
                (current["id"],),
            )
            prev_id = str(current.get("promoted_from") or "")
            if prev_id:
                conn.execute(
                    "UPDATE deployments SET status = 'superseded', finished_at = ?"
                    " WHERE id = ? AND project_id = ? AND status IN ('healthy', 'live', 'running')",
                    (dbmod.now_iso(), prev_id, id),
                )
            finished = _finish_healthy(conn, _get_deployment(conn, id, dep))
            return _deploy_out(finished)
        # rolling: single step straight to healthy
        finished = _finish_healthy(conn, current)
        return _deploy_out(finished)


@router.post("/{id}/deployments/{dep}/rollback")
def rollback_deployment(
    id: str,
    dep: str,
    payload: dict = Body(default_factory=dict),
    user: dict = Depends(get_current_user),
):
    """Roll a deployment back. 409 only when already rolled back."""
    with dbmod.get_db() as conn:
        _ensure_deploy_columns(conn)
        project = _scoped_project(conn, id, user)
        org_id = str(project["org_id"])
        current = _get_deployment(conn, id, dep)
        if str(current.get("status")) == "rolled_back":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "already_rolled_back",
                        "message": "Deployment is already rolled back"},
            )
        previous = str(current.get("status"))
        now = dbmod.now_iso()
        conn.execute(
            "UPDATE deployments SET status = 'rolled_back', finished_at = ? WHERE id = ?",
            (now, current["id"]),
        )
        reason = str(payload.get("reason") or "")
        meta: dict[str, Any] = {"from": previous}
        if reason:
            meta["reason"] = reason
        if previous == "healthy":
            meta["note"] = "healthy deployment superseded by rollback"
        _audit(conn, org_id, str(user["id"]), "deployment.rollback",
               current["id"], meta)
        row = _get_deployment(conn, id, dep)
    eventbus.publish(org_id, "deployment.rolled_back",
                     {"project_id": id, "deployment_id": current["id"],
                      "from": previous})
    return _deploy_out(row)
