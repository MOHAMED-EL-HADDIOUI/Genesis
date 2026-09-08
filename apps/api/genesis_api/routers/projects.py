"""Project CRUD, lifecycle controls, and tenant-scoped sub-resources.

Every endpoint is tenant-scoped: the caller's ``org_id`` (resolved from
their memberships, or from an explicit ``?org_id=`` that they belong to)
filters all reads and is stamped on all writes.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status

from genesis_api import db as dbmod
from genesis_api import events as eventbus
from genesis_api import state as statemod
from genesis_api.schemas import ProjectCreate, ProjectUpdate
from genesis_api.security import assert_org_access, get_current_user, resolve_org_id

router = APIRouter(prefix="/api/v1/projects", tags=["projects"])


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _clamp_page(limit: int = 50, offset: int = 0) -> tuple[int, int]:
    try:
        limit = max(1, min(int(limit), 200))
    except (TypeError, ValueError):
        limit = 50
    try:
        offset = max(0, int(offset))
    except (TypeError, ValueError):
        offset = 0
    return limit, offset


def _parse_json(text: Any, default: Any) -> Any:
    if isinstance(text, (dict, list)):
        return text
    if not text:
        return default
    try:
        return json.loads(str(text))
    except (ValueError, TypeError):
        return default


def _project_out(row: dict[str, Any]) -> dict[str, Any]:
    state = row.get("state") or "draft"
    return {
        "id": row["id"],
        "org_id": row["org_id"],
        "key": row.get("key") or "",
        "name": row.get("name") or "",
        "description": row.get("description") or "",
        "state": state,
        "status": statemod.status_for_state(state),
        "current_phase": row.get("current_phase") or state,
        "config": _parse_json(row.get("config_json"), {}),
        "created_by": row.get("created_by"),
        "created_at": row.get("created_at") or "",
        "updated_at": row.get("updated_at") or "",
    }


def _get_project(conn, project_id: str, org_id: str) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM projects WHERE id = ? AND org_id = ?", (project_id, org_id)
    ).fetchone()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Project not found"},
        )
    return dbmod.row_to_dict(row)


def _audit(
    conn,
    org_id: str,
    actor_id: str,
    action: str,
    entity: str,
    entity_id: str,
    meta: dict[str, Any] | None = None,
    request_id: str = "",
) -> None:
    conn.execute(
        "INSERT INTO audit_logs(id, org_id, actor_id, action, entity, entity_id,"
        " meta_json, request_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            dbmod.gen_id(),
            org_id,
            actor_id,
            action,
            entity,
            entity_id,
            json.dumps(meta or {}, separators=(",", ":")),
            request_id,
            dbmod.now_iso(),
        ),
    )


def _slug_key(name: str) -> str:
    import re

    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    return (slug or "project")[:60]


def _page(items: list[Any], total: int, limit: int, offset: int) -> dict[str, Any]:
    return {"items": items, "total": total, "limit": limit, "offset": offset}


# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------

@router.get("")
def list_projects(
    org_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: dict = Depends(get_current_user),
):
    """List projects visible to the caller with pagination."""
    limit, offset = _clamp_page(limit, offset)
    with dbmod.get_db() as conn:
        where: str
        args: list[Any]
        if org_id:
            scope = assert_org_access(user, org_id)
            where, args = ("WHERE org_id = ?", [scope])
        elif str(user.get("role")) == "admin" and not user.get("org_id"):
            where, args = ("", [])
        else:
            scope = resolve_org_id(user, None)
            where, args = ("WHERE org_id = ?", [scope])
        total = conn.execute(f"SELECT COUNT(*) AS n FROM projects {where}", args).fetchone()
        rows = conn.execute(
            f"SELECT * FROM projects {where} ORDER BY created_at DESC LIMIT ? OFFSET ?",
            [*args, limit, offset],
        ).fetchall()
        items = [_project_out(dbmod.row_to_dict(r)) for r in rows]
        return _page(items, int(total["n"]), limit, offset)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_project(body: ProjectCreate, user: dict = Depends(get_current_user)):
    """Create a project inside the caller's org."""
    org_id = resolve_org_id(user, body.org_id)
    now = dbmod.now_iso()
    key = (body.key or _slug_key(body.name)).strip()[:60]
    description = body.description or body.idea or ""
    config = dict(body.config or {})
    if body.idea and "idea" not in config:
        config["idea"] = body.idea
    with dbmod.get_db() as conn:
        base, candidate, i = key, key, 2
        while conn.execute(
            "SELECT 1 FROM projects WHERE org_id = ? AND key = ?", (org_id, candidate)
        ).fetchone():
            candidate = f"{base}-{i}"[:60]
            i += 1
        pid = dbmod.gen_id()
        try:
            config_json = json.dumps(config, separators=(",", ":"))
        except (TypeError, ValueError):
            config_json = "{}"
        conn.execute(
            "INSERT INTO projects(id, org_id, key, name, description, state,"
            " current_phase, config_json, created_by, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, 'draft', 'draft', ?, ?, ?, ?)",
            (pid, org_id, candidate, body.name.strip(), description,
             config_json, str(user["id"]), now, now),
        )
        _audit(conn, org_id, str(user["id"]), "project.create", "project", pid,
               {"key": candidate, "name": body.name})
        project = _get_project(conn, pid, org_id)
    eventbus.publish(org_id, "project.created", {"project_id": pid, "key": candidate})
    return _project_out(project)


@router.get("/{project_id}")
def get_project(project_id: str, user: dict = Depends(get_current_user)):
    """Fetch one project (must belong to the caller's org)."""
    with dbmod.get_db() as conn:
        row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Project not found"})
        project = dbmod.row_to_dict(row)
        assert_org_access(user, str(project["org_id"]))
        return _project_out(project)


@router.patch("/{project_id}")
def update_project(project_id: str, body: ProjectUpdate, user: dict = Depends(get_current_user)):
    """Update name/description/config of a project."""
    with dbmod.get_db() as conn:
        row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Project not found"})
        project = dbmod.row_to_dict(row)
        org_id = assert_org_access(user, str(project["org_id"]))
        updates: dict[str, Any] = {"updated_at": dbmod.now_iso()}
        if body.name is not None and body.name.strip():
            updates["name"] = body.name.strip()
        if body.description is not None:
            updates["description"] = body.description
        if body.config is not None:
            try:
                updates["config_json"] = json.dumps(body.config, separators=(",", ":"))
            except (TypeError, ValueError) as exc:
                raise HTTPException(status_code=422, detail={"code": "invalid_config", "message": f"config is not JSON-serializable: {exc}"}) from exc
        sets = ", ".join(f"{k} = ?" for k in updates)
        conn.execute(
            f"UPDATE projects SET {sets} WHERE id = ?", (*updates.values(), project_id)
        )
        _audit(conn, org_id, str(user["id"]), "project.update", "project", project_id, {"fields": sorted(updates)})
        return _project_out(_get_project(conn, project_id, org_id))


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(project_id: str, user: dict = Depends(get_current_user)):
    """Delete a project and its dependent rows (FK cascade)."""
    with dbmod.get_db() as conn:
        row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Project not found"})
        project = dbmod.row_to_dict(row)
        org_id = assert_org_access(user, str(project["org_id"]))
        conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
        _audit(conn, org_id, str(user["id"]), "project.delete", "project", project_id, {})
    eventbus.publish(org_id, "project.deleted", {"project_id": project_id})
    return None


# ---------------------------------------------------------------------------
# lifecycle controls
# ---------------------------------------------------------------------------

def _transition(project_id: str, action: str, user: dict, extra: dict | None = None) -> dict:
    target = statemod.target_for_action(action)
    if target is None:
        raise HTTPException(status_code=400, detail={"code": "unknown_action", "message": f"Unknown action {action!r}"})
    with dbmod.get_db() as conn:
        row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Project not found"})
        project = dbmod.row_to_dict(row)
        org_id = assert_org_access(user, str(project["org_id"]))
        current = str(project.get("state") or "draft")
        try:
            statemod.assert_transition(current, target)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail={"code": "illegal_transition", "message": str(exc)}) from exc
        now = dbmod.now_iso()
        conn.execute(
            "UPDATE projects SET state = ?, current_phase = ?, updated_at = ? WHERE id = ?",
            (target, target, now, project_id),
        )
        _audit(conn, org_id, str(user["id"]), f"project.{action}", "project", project_id,
               {"from": current, "to": target, **(extra or {})})
        updated = _get_project(conn, project_id, org_id)
    eventbus.publish(org_id, f"project.{action}", {"project_id": project_id, "from": current, "to": target})
    return _project_out(updated)


@router.post("/{project_id}/run")
def run_project(project_id: str, user: dict = Depends(get_current_user)):
    """Transition to ``in_progress`` then execute the full factory pipeline synchronously."""
    transitioned = _transition(project_id, "run", user)
    with dbmod.get_db() as conn:
        row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        if row is None:
            return transitioned
        project = dbmod.row_to_dict(row)
        org_id = str(project["org_id"])
        from genesis_api import factory as factorymod

        summary = factorymod.run_factory(conn, project, org_id, str(user["id"]))
        updated = _get_project(conn, project_id, org_id)
        out = _project_out(updated)
        out["factory"] = summary
        return out


@router.post("/{project_id}/pause")
def pause_project(project_id: str, user: dict = Depends(get_current_user)):
    """Pause a running project."""
    return _transition(project_id, "pause", user)


@router.post("/{project_id}/cancel")
def cancel_project(project_id: str, user: dict = Depends(get_current_user)):
    """Cancel a project (terminal)."""
    return _transition(project_id, "cancel", user)


@router.post("/{project_id}/approve")
def approve_project(project_id: str, payload: dict = Body(default_factory=dict), user: dict = Depends(get_current_user)):
    """Record an approval decision and move the project to ``review``."""
    with dbmod.get_db() as conn:
        row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Project not found"})
        project = dbmod.row_to_dict(row)
        org_id = assert_org_access(user, str(project["org_id"]))
        conn.execute(
            "INSERT INTO decisions(id, org_id, project_id, phase, title, rationale,"
            " decided_by, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'approved', ?)",
            (dbmod.gen_id(), org_id, project_id, str(project.get("state") or ""),
             str(payload.get("title") or f"Approve {project.get('name')}"),
             str(payload.get("rationale") or ""), str(user["id"]), dbmod.now_iso()),
        )
    return _transition(project_id, "approve", user, {"by": str(user["id"])})


@router.post("/{project_id}/retry")
def retry_project(project_id: str, user: dict = Depends(get_current_user)):
    """Retry a paused/paused-ish project back to ``in_progress``."""
    return _transition(project_id, "retry", user)


@router.post("/{project_id}/rollback")
def rollback_project(
    project_id: str,
    payload: dict = Body(default_factory=dict),
    user: dict = Depends(get_current_user),
):
    """Roll a project back to ``planned`` and log the reason."""
    reason = str(payload.get("reason") or payload.get("rationale") or "")
    return _transition(project_id, "rollback", user, {"reason": reason})


# ---------------------------------------------------------------------------
# sub-resources
# ---------------------------------------------------------------------------

def _scoped_project(conn, project_id: str, user: dict) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Project not found"})
    project = dbmod.row_to_dict(row)
    assert_org_access(user, str(project["org_id"]))
    return project


@router.get("/{project_id}/workflow")
def list_tasks(
    project_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: dict = Depends(get_current_user),
):
    """Paginated workflow tasks for a project."""
    limit, offset = _clamp_page(limit, offset)
    with dbmod.get_db() as conn:
        project = _scoped_project(conn, project_id, user)
        total = conn.execute(
            "SELECT COUNT(*) AS n FROM workflows_tasks WHERE project_id = ?", (project_id,)
        ).fetchone()
        rows = conn.execute(
            "SELECT * FROM workflows_tasks WHERE project_id = ?"
            " ORDER BY created_at DESC LIMIT ? OFFSET ?",
            (project_id, limit, offset),
        ).fetchall()
        items = [
            {
                "id": r["id"], "project_id": r["project_id"], "kind": r["kind"],
                "title": r["title"], "status": r["status"], "phase": r["phase"] or "",
                "agent": r["agent"] or "", "attempts": int(r["attempts"] or 0),
                "error": r["error"] or "", "created_at": r["created_at"] or "",
                "updated_at": r["updated_at"] or "",
            }
            for r in rows
        ]
        return _page(items, int(total["n"]), limit, offset)


@router.post("/{project_id}/workflow", status_code=status.HTTP_201_CREATED)
def create_task(project_id: str, payload: dict = Body(default_factory=dict), user: dict = Depends(get_current_user)):
    """Enqueue a workflow task for a project."""
    title = str(payload.get("title") or "Untitled task")
    with dbmod.get_db() as conn:
        project = _scoped_project(conn, project_id, user)
        org_id = str(project["org_id"])
        tid = dbmod.gen_id()
        now = dbmod.now_iso()
        conn.execute(
            "INSERT INTO workflows_tasks(id, org_id, project_id, kind, title, status,"
            " phase, agent, input_json, output_json, error, attempts, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, 'pending', ?, ?, ?, '{}', '', 0, ?, ?)",
            (tid, org_id, project_id, str(payload.get("kind") or "task")[:60], title[:300],
             str(payload.get("phase") or "")[:120], str(payload.get("agent") or "")[:120],
             json.dumps(payload.get("input") or payload.get("meta") or {}, default=str),
             now, now),
        )
        _audit(conn, org_id, str(user["id"]), "task.create", "task", tid, {"project_id": project_id})
    eventbus.publish(org_id, "task.created", {"project_id": project_id, "task_id": tid})
    return {"id": tid, "project_id": project_id, "title": title, "status": "pending"}


@router.get("/{project_id}/agents")
def list_agents(
    project_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: dict = Depends(get_current_user),
):
    """Paginated agent runs for a project."""
    limit, offset = _clamp_page(limit, offset)
    with dbmod.get_db() as conn:
        _scoped_project(conn, project_id, user)
        total = conn.execute("SELECT COUNT(*) AS n FROM agent_runs WHERE project_id = ?", (project_id,)).fetchone()
        rows = conn.execute(
            "SELECT * FROM agent_runs WHERE project_id = ? ORDER BY created_at DESC LIMIT ? OFFSET ?",
            (project_id, limit, offset),
        ).fetchall()
        return _page([dbmod.row_to_dict(r) for r in rows], int(total["n"]), limit, offset)


@router.post("/{project_id}/agents", status_code=status.HTTP_201_CREATED)
def create_agent_run(project_id: str, payload: dict = Body(default_factory=dict), user: dict = Depends(get_current_user)):
    """Record an agent run for a project."""
    from genesis_api.config import get_settings as _gs

    with dbmod.get_db() as conn:
        project = _scoped_project(conn, project_id, user)
        org_id = str(project["org_id"])
        rid = dbmod.gen_id()
        now = dbmod.now_iso()
        conn.execute(
            "INSERT INTO agent_runs(id, org_id, project_id, task_id, agent, model, status,"
            " started_at, usage_json, error, created_at) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, '{}', '', ?)",
            (rid, org_id, project_id, payload.get("task_id"),
             str(payload.get("agent") or "agent")[:120],
             str(payload.get("model") or _gs().default_model)[:120], now, now),
        )
        _audit(conn, org_id, str(user["id"]), "agent_run.create", "agent_run", rid, {"project_id": project_id})
    eventbus.publish(org_id, "agent_run.created", {"project_id": project_id, "run_id": rid})
    return {"id": rid, "project_id": project_id, "status": "pending"}


@router.get("/{project_id}/artifacts")
def list_artifacts(
    project_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: dict = Depends(get_current_user),
):
    """Paginated artifacts for a project."""
    limit, offset = _clamp_page(limit, offset)
    with dbmod.get_db() as conn:
        _scoped_project(conn, project_id, user)
        total = conn.execute("SELECT COUNT(*) AS n FROM artifacts WHERE project_id = ?", (project_id,)).fetchone()
        rows = conn.execute(
            "SELECT * FROM artifacts WHERE project_id = ? ORDER BY created_at DESC LIMIT ? OFFSET ?",
            (project_id, limit, offset),
        ).fetchall()
        items = [
            {"id": r["id"], "project_id": r["project_id"], "kind": r["kind"], "name": r["name"],
             "path": r["path"] or "", "size_bytes": int(r["size_bytes"] or 0),
             "sha256": r["sha256"] or "", "mime": r["mime"] or "application/octet-stream",
             "created_at": r["created_at"] or ""}
            for r in rows
        ]
        return _page(items, int(total["n"]), limit, offset)


@router.post("/{project_id}/artifacts", status_code=status.HTTP_201_CREATED)
def create_artifact(project_id: str, payload: dict = Body(default_factory=dict), user: dict = Depends(get_current_user)):
    """Register an artifact for a project."""
    name = str(payload.get("name") or "artifact")
    with dbmod.get_db() as conn:
        project = _scoped_project(conn, project_id, user)
        org_id = str(project["org_id"])
        aid = dbmod.gen_id()
        conn.execute(
            "INSERT INTO artifacts(id, org_id, project_id, run_id, kind, name, path,"
            " size_bytes, sha256, mime, meta_json, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (aid, org_id, project_id, payload.get("run_id"),
             str(payload.get("kind") or "file")[:60], name[:300],
             str(payload.get("path") or "")[:500], int(payload.get("size_bytes") or 0),
             str(payload.get("sha256") or "")[:128],
             str(payload.get("mime") or "application/octet-stream")[:120],
             json.dumps(payload.get("meta") or {}, default=str), dbmod.now_iso()),
        )
        _audit(conn, org_id, str(user["id"]), "artifact.create", "artifact", aid, {"project_id": project_id})
    eventbus.publish(org_id, "artifact.created", {"project_id": project_id, "artifact_id": aid})
    return {"id": aid, "project_id": project_id, "name": name}


@router.get("/{project_id}/issues")
def list_issues(
    project_id: str,
    status_f: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: dict = Depends(get_current_user),
):
    """Paginated issues for a project, optionally filtered by status."""
    limit, offset = _clamp_page(limit, offset)
    with dbmod.get_db() as conn:
        _scoped_project(conn, project_id, user)
        args: list[Any] = [project_id]
        where = "WHERE project_id = ?"
        if status_f:
            where += " AND status = ?"
            args.append(status_f)
        total = conn.execute(f"SELECT COUNT(*) AS n FROM issues {where}", args).fetchone()
        rows = conn.execute(
            f"SELECT * FROM issues {where} ORDER BY created_at DESC LIMIT ? OFFSET ?",
            (*args, limit, offset),
        ).fetchall()
        items = [
            {"id": r["id"], "project_id": r["project_id"], "severity": r["severity"],
             "title": r["title"], "body": r["body"] or "", "status": r["status"],
             "source": r["source"] or "system", "created_at": r["created_at"] or ""}
            for r in rows
        ]
        return _page(items, int(total["n"]), limit, offset)


@router.post("/{project_id}/issues", status_code=status.HTTP_201_CREATED)
def create_issue(project_id: str, payload: dict = Body(default_factory=dict), user: dict = Depends(get_current_user)):
    """Open an issue on a project."""
    title = str(payload.get("title") or "").strip()
    if not title:
        raise HTTPException(status_code=422, detail={"code": "title_required", "message": "Issue title is required"})
    with dbmod.get_db() as conn:
        project = _scoped_project(conn, project_id, user)
        org_id = str(project["org_id"])
        iid = dbmod.gen_id()
        conn.execute(
            "INSERT INTO issues(id, org_id, project_id, severity, title, body, status, source, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, 'open', ?, ?)",
            (iid, org_id, project_id, str(payload.get("severity") or "medium")[:20],
             title[:300], str(payload.get("body") or ""),
             str(payload.get("source") or "api")[:60], dbmod.now_iso()),
        )
        _audit(conn, org_id, str(user["id"]), "issue.create", "issue", iid, {"project_id": project_id})
    eventbus.publish(org_id, "issue.created", {"project_id": project_id, "issue_id": iid})
    return {"id": iid, "project_id": project_id, "status": "open", "title": title}


@router.patch("/{project_id}/issues/{issue_id}")
def update_issue(project_id: str, issue_id: str, payload: dict = Body(default_factory=dict), user: dict = Depends(get_current_user)):
    """Update an issue's status/severity/body; resolving stamps ``resolved_at``."""
    allowed_status = {"open", "triaged", "in_progress", "resolved", "closed", "wontfix"}
    with dbmod.get_db() as conn:
        project = _scoped_project(conn, project_id, user)
        org_id = str(project["org_id"])
        row = conn.execute(
            "SELECT * FROM issues WHERE id = ? AND project_id = ?", (issue_id, project_id)
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Issue not found"})
        updates: dict[str, Any] = {}
        if "status" in payload:
            st = str(payload["status"])
            if st not in allowed_status:
                raise HTTPException(status_code=422, detail={"code": "bad_status", "message": f"status must be one of {sorted(allowed_status)}"})
            updates["status"] = st
            if st in ("resolved", "closed"):
                updates["resolved_at"] = dbmod.now_iso()
        if "severity" in payload:
            updates["severity"] = str(payload["severity"])[:20]
        if "body" in payload:
            updates["body"] = str(payload["body"])
        if "title" in payload and str(payload["title"]).strip():
            updates["title"] = str(payload["title"]).strip()[:300]
        if updates:
            sets = ", ".join(f"{k} = ?" for k in updates)
            conn.execute(f"UPDATE issues SET {sets} WHERE id = ?", (*updates.values(), issue_id))
        _audit(conn, org_id, str(user["id"]), "issue.update", "issue", issue_id, {"fields": sorted(updates)})
        updated = dbmod.row_to_dict(conn.execute("SELECT * FROM issues WHERE id = ?", (issue_id,)).fetchone())
    return updated


@router.get("/{project_id}/tests")
def list_tests(
    project_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: dict = Depends(get_current_user),
):
    """Paginated test runs for a project."""
    limit, offset = _clamp_page(limit, offset)
    with dbmod.get_db() as conn:
        _scoped_project(conn, project_id, user)
        total = conn.execute("SELECT COUNT(*) AS n FROM test_runs WHERE project_id = ?", (project_id,)).fetchone()
        rows = conn.execute(
            "SELECT * FROM test_runs WHERE project_id = ? ORDER BY created_at DESC LIMIT ? OFFSET ?",
            (project_id, limit, offset),
        ).fetchall()
        items = [
            {"id": r["id"], "project_id": r["project_id"], "suite": r["suite"], "status": r["status"],
             "passed": int(r["passed"] or 0), "failed": int(r["failed"] or 0),
             "skipped": int(r["skipped"] or 0), "duration_ms": int(r["duration_ms"] or 0),
             "created_at": r["created_at"] or ""}
            for r in rows
        ]
        return _page(items, int(total["n"]), limit, offset)


@router.post("/{project_id}/tests", status_code=status.HTTP_201_CREATED)
def create_test_run(project_id: str, payload: dict = Body(default_factory=dict), user: dict = Depends(get_current_user)):
    """Record a test run for a project."""
    with dbmod.get_db() as conn:
        project = _scoped_project(conn, project_id, user)
        org_id = str(project["org_id"])
        tid = dbmod.gen_id()
        conn.execute(
            "INSERT INTO test_runs(id, org_id, project_id, suite, status, passed, failed,"
            " skipped, duration_ms, report_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (tid, org_id, project_id, str(payload.get("suite") or "default")[:120],
             str(payload.get("status") or "passed")[:30], int(payload.get("passed") or 0),
             int(payload.get("failed") or 0), int(payload.get("skipped") or 0),
             int(payload.get("duration_ms") or 0),
             json.dumps(payload.get("report") or {}, default=str), dbmod.now_iso()),
        )
        _audit(conn, org_id, str(user["id"]), "test_run.create", "test_run", tid, {"project_id": project_id})
    eventbus.publish(org_id, "test_run.created", {"project_id": project_id, "test_run_id": tid})
    return {"id": tid, "project_id": project_id}


@router.get("/{project_id}/security")
def list_scans(
    project_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: dict = Depends(get_current_user),
):
    """Paginated security scans for a project."""
    limit, offset = _clamp_page(limit, offset)
    with dbmod.get_db() as conn:
        _scoped_project(conn, project_id, user)
        total = conn.execute("SELECT COUNT(*) AS n FROM security_scans WHERE project_id = ?", (project_id,)).fetchone()
        rows = conn.execute(
            "SELECT * FROM security_scans WHERE project_id = ? ORDER BY created_at DESC LIMIT ? OFFSET ?",
            (project_id, limit, offset),
        ).fetchall()
        items = [
            {"id": r["id"], "project_id": r["project_id"], "scanner": r["scanner"], "status": r["status"],
             "findings_count": int(r["findings_count"] or 0), "critical": int(r["critical"] or 0),
             "high": int(r["high"] or 0), "medium": int(r["medium"] or 0), "low": int(r["low"] or 0),
             "created_at": r["created_at"] or ""}
            for r in rows
        ]
        return _page(items, int(total["n"]), limit, offset)


@router.post("/{project_id}/security", status_code=status.HTTP_201_CREATED)
def create_scan(project_id: str, payload: dict = Body(default_factory=dict), user: dict = Depends(get_current_user)):
    """Record a security scan for a project."""
    with dbmod.get_db() as conn:
        project = _scoped_project(conn, project_id, user)
        org_id = str(project["org_id"])
        sid = dbmod.gen_id()
        conn.execute(
            "INSERT INTO security_scans(id, org_id, project_id, scanner, status, findings_count,"
            " critical, high, medium, low, report_json, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (sid, org_id, project_id, str(payload.get("scanner") or "semgrep")[:120],
             str(payload.get("status") or "completed")[:30], int(payload.get("findings_count") or 0),
             int(payload.get("critical") or 0), int(payload.get("high") or 0),
             int(payload.get("medium") or 0), int(payload.get("low") or 0),
             json.dumps(payload.get("report") or {}, default=str), dbmod.now_iso()),
        )
        _audit(conn, org_id, str(user["id"]), "security_scan.create", "security_scan", sid, {"project_id": project_id})
    eventbus.publish(org_id, "security_scan.created", {"project_id": project_id, "scan_id": sid})
    return {"id": sid, "project_id": project_id}


@router.get("/{project_id}/deployments")
def list_deployments(
    project_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: dict = Depends(get_current_user),
):
    """Paginated deployments for a project."""
    limit, offset = _clamp_page(limit, offset)
    with dbmod.get_db() as conn:
        _scoped_project(conn, project_id, user)
        total = conn.execute("SELECT COUNT(*) AS n FROM deployments WHERE project_id = ?", (project_id,)).fetchone()
        rows = conn.execute(
            "SELECT * FROM deployments WHERE project_id = ? ORDER BY created_at DESC LIMIT ? OFFSET ?",
            (project_id, limit, offset),
        ).fetchall()
        items = [
            {"id": r["id"], "project_id": r["project_id"], "environment": r["environment"],
             "status": r["status"], "version": r["version"] or "v0.0.1",
             "url": r["url"] or "", "created_at": r["created_at"] or ""}
            for r in rows
        ]
        return _page(items, int(total["n"]), limit, offset)


@router.post("/{project_id}/deployments", status_code=status.HTTP_201_CREATED)
def create_deployment(project_id: str, payload: dict = Body(default_factory=dict), user: dict = Depends(get_current_user)):
    """Create a deployment record for a project."""
    with dbmod.get_db() as conn:
        project = _scoped_project(conn, project_id, user)
        org_id = str(project["org_id"])
        did = dbmod.gen_id()
        conn.execute(
            "INSERT INTO deployments(id, org_id, project_id, environment, status, version,"
            " url, commit_sha, created_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (did, org_id, project_id, str(payload.get("environment") or "development")[:60],
             str(payload.get("status") or "pending")[:30], str(payload.get("version") or "v0.0.1")[:60],
             str(payload.get("url") or "")[:500], str(payload.get("commit_sha") or "")[:120],
             str(user["id"]), dbmod.now_iso()),
        )
        _audit(conn, org_id, str(user["id"]), "deployment.create", "deployment", did, {"project_id": project_id})
    eventbus.publish(org_id, "deployment.created", {"project_id": project_id, "deployment_id": did})
    return {"id": did, "project_id": project_id, "status": str(payload.get("status") or "pending")}


@router.get("/{project_id}/files")
def list_files(
    project_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: dict = Depends(get_current_user),
):
    """Paginated file entries for a project."""
    limit, offset = _clamp_page(limit, offset)
    with dbmod.get_db() as conn:
        _scoped_project(conn, project_id, user)
        total = conn.execute("SELECT COUNT(*) AS n FROM files WHERE project_id = ?", (project_id,)).fetchone()
        rows = conn.execute(
            "SELECT id, org_id, project_id, path, content_hash, size_bytes, mime, created_at, updated_at"
            " FROM files WHERE project_id = ? ORDER BY path ASC LIMIT ? OFFSET ?",
            (project_id, limit, offset),
        ).fetchall()
        return _page([dbmod.row_to_dict(r) for r in rows], int(total["n"]), limit, offset)


@router.post("/{project_id}/files", status_code=status.HTTP_201_CREATED)
def upsert_file(project_id: str, payload: dict = Body(default_factory=dict), user: dict = Depends(get_current_user)):
    """Create or replace a file entry (content stored inline for the foundation)."""
    path = str(payload.get("path") or "").strip().lstrip("/")
    if not path:
        raise HTTPException(status_code=422, detail={"code": "path_required", "message": "File path is required"})
    content = str(payload.get("content") or "")
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
    with dbmod.get_db() as conn:
        project = _scoped_project(conn, project_id, user)
        org_id = str(project["org_id"])
        now = dbmod.now_iso()
        existing = conn.execute(
            "SELECT id FROM files WHERE project_id = ? AND path = ?", (project_id, path)
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE files SET content_hash = ?, size_bytes = ?, mime = ?,"
                " content_text = ?, updated_at = ? WHERE id = ?",
                (digest, len(content.encode("utf-8")),
                 str(payload.get("mime") or "text/plain")[:120], content, now, existing["id"]),
            )
            fid = str(existing["id"])
        else:
            fid = dbmod.gen_id()
            conn.execute(
                "INSERT INTO files(id, org_id, project_id, path, content_hash, size_bytes,"
                " mime, content_text, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (fid, org_id, project_id, path[:500], digest, len(content.encode("utf-8")),
                 str(payload.get("mime") or "text/plain")[:120], content, now, now),
            )
        _audit(conn, org_id, str(user["id"]), "file.upsert", "file", fid, {"project_id": project_id, "path": path})
    eventbus.publish(org_id, "file.upserted", {"project_id": project_id, "file_id": fid, "path": path})
    return {"id": fid, "project_id": project_id, "path": path, "sha256": digest}


@router.get("/{project_id}/metrics")
def project_metrics(project_id: str, user: dict = Depends(get_current_user)):
    """Aggregate counts, test totals, and model spend for one project."""
    with dbmod.get_db() as conn:
        project = _scoped_project(conn, project_id, user)
        org_id = str(project["org_id"])
        counts: dict[str, int] = {}
        for table in ("workflows_tasks", "agent_runs", "artifacts", "files", "issues",
                       "test_runs", "security_scans", "deployments", "decisions"):
            row = conn.execute(
                f"SELECT COUNT(*) AS n FROM {table} WHERE project_id = ?", (project_id,)
            ).fetchone()
            counts[table] = int(row["n"])
        open_issues = conn.execute(
            "SELECT COUNT(*) AS n FROM issues WHERE project_id = ? AND status NOT IN ('resolved','closed')",
            (project_id,),
        ).fetchone()
        usage = conn.execute(
            "SELECT COALESCE(SUM(prompt_tokens),0) AS p, COALESCE(SUM(completion_tokens),0) AS c,"
            " COALESCE(SUM(cost_usd),0) AS s FROM model_usage WHERE project_id = ?",
            (project_id,),
        ).fetchone()
        budget = conn.execute(
            "SELECT limit_usd, spent_usd, period FROM budgets WHERE org_id = ? AND project_id = ?"
            " UNION ALL SELECT limit_usd, spent_usd, period FROM budgets"
            " WHERE org_id = ? AND project_id = '' LIMIT 1",
            (org_id, project_id, org_id),
        ).fetchone()
    return {
        "project_id": project_id,
        "state": project.get("state"),
        "counts": counts,
        "open_issues": int(open_issues["n"]),
        "model_usage": {
            "prompt_tokens": int(usage["p"] or 0),
            "completion_tokens": int(usage["c"] or 0),
            "cost_usd": float(usage["s"] or 0.0),
        },
        "budget": dict(budget) if budget is None else {"limit_usd": float(budget["limit_usd"]), "spent_usd": float(budget["spent_usd"]), "period": budget["period"]}
        if budget is not None else None,
    }


@router.get("/{project_id}/decisions")
def list_decisions(
    project_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: dict = Depends(get_current_user),
):
    """Paginated approval/decision records for a project."""
    limit, offset = _clamp_page(limit, offset)
    with dbmod.get_db() as conn:
        _scoped_project(conn, project_id, user)
        total = conn.execute("SELECT COUNT(*) AS n FROM decisions WHERE project_id = ?", (project_id,)).fetchone()
        rows = conn.execute(
            "SELECT * FROM decisions WHERE project_id = ? ORDER BY created_at DESC LIMIT ? OFFSET ?",
            (project_id, limit, offset),
        ).fetchall()
        return _page([dbmod.row_to_dict(r) for r in rows], int(total["n"]), limit, offset)


@router.post("/{project_id}/decisions", status_code=status.HTTP_201_CREATED)
def create_decision(project_id: str, payload: dict = Body(default_factory=dict), user: dict = Depends(get_current_user)):
    """Record a decision (approval, rejection, or note) on a project."""
    title = str(payload.get("title") or "").strip()
    if not title:
        raise HTTPException(status_code=422, detail={"code": "title_required", "message": "Decision title is required"})
    with dbmod.get_db() as conn:
        project = _scoped_project(conn, project_id, user)
        org_id = str(project["org_id"])
        did = dbmod.gen_id()
        conn.execute(
            "INSERT INTO decisions(id, org_id, project_id, phase, title, rationale,"
            " decided_by, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (did, org_id, project_id, str(payload.get("phase") or project.get("state") or "")[:120],
             title[:300], str(payload.get("rationale") or ""),
             str(user["id"]), str(payload.get("status") or "pending")[:30], dbmod.now_iso()),
        )
        _audit(conn, org_id, str(user["id"]), "decision.create", "decision", did, {"project_id": project_id})
    eventbus.publish(org_id, "decision.created", {"project_id": project_id, "decision_id": did})
    return {"id": did, "project_id": project_id, "title": title}
