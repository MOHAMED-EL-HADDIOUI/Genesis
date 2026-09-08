"""Durable workflow engine API: tenant-scoped CRUD + run controls.

Endpoints (all under ``/api/v1/projects``):
  - ``POST /{project_id}/workflows`` — validate a task DAG (cycle -> 400)
    and persist it as PENDING with PENDING tasks;
  - ``GET /{project_id}/workflows`` — paginated list;
  - ``GET /{project_id}/workflows/{workflow_id}`` — workflow + tasks + levels;
  - ``POST .../start`` — execute ready levels synchronously;
  - ``POST .../retry`` — retry one failed task (``{"task_id": ...}``) or all;
  - ``POST .../cancel`` — cancel the workflow.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status

from genesis_api import db as dbmod
from genesis_api.security import assert_org_access, get_current_user

try:  # repo-root layout (`packages/` not a package): fall back to flat names
    from packages.workflow.engine import WorkflowEngine  # type: ignore
    from packages.workflow.graph import TaskGraph  # type: ignore
except Exception:
    from workflow.engine import WorkflowEngine  # type: ignore
    from workflow.graph import TaskGraph  # type: ignore

router = APIRouter(prefix="/api/v1/projects", tags=["workflows"])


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


def _page(items: list[Any], total: int, limit: int, offset: int) -> dict[str, Any]:
    return {"items": items, "total": total, "limit": limit, "offset": offset}


def _scoped_project(conn, project_id: str, user: dict) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404,
                            detail={"code": "not_found", "message": "Project not found"})
    project = dbmod.row_to_dict(row)
    assert_org_access(user, str(project["org_id"]))
    return project


def _get_workflow(project_id: str, workflow_id: str) -> dict[str, Any]:
    wf = WorkflowEngine().get(str(workflow_id))
    if str(wf.get("project_id") or "") != str(project_id):
        raise HTTPException(status_code=404,
                            detail={"code": "not_found", "message": "Workflow not found"})
    return wf


def _audit(conn, org_id: str, actor_id: str, action: str,
           entity_id: str, meta: dict[str, Any] | None = None) -> None:
    conn.execute(
        "INSERT INTO audit_logs(id, org_id, actor_id, action, entity, entity_id,"
        " meta_json, request_id, created_at) VALUES (?, ?, ?, ?, 'workflow', ?, ?, '', ?)",
        (dbmod.gen_id(), org_id, actor_id, action, entity_id,
         json.dumps(meta or {}, separators=(",", ":")), dbmod.now_iso()),
    )


def _emit(project_id: str, event: str, data: dict[str, Any] | None = None) -> None:
    try:
        from genesis_api import events as eventbus  # type: ignore

        eventbus.publish(str(project_id), str(event), dict(data or {}))
    except Exception:
        pass


def _build_graph(raw_tasks: Any) -> TaskGraph:
    if not isinstance(raw_tasks, list) or not raw_tasks:
        raise HTTPException(status_code=422,
                            detail={"code": "tasks_required",
                                    "message": "tasks must be a non-empty list"})
    graph = TaskGraph()
    for i, spec in enumerate(raw_tasks):
        if not isinstance(spec, dict):
            raise HTTPException(status_code=422,
                                detail={"code": "bad_task",
                                        "message": f"tasks[{i}] must be an object"})
        tid = str(spec.get("id") or spec.get("task_id") or f"task-{i + 1}").strip()[:120]
        try:
            graph.add_task(
                tid,
                agent=str(spec.get("agent") or "")[:120],
                title=str(spec.get("title") or tid)[:300],
                deps=[str(d) for d in (spec.get("deps") or [])],
                max_attempts=spec.get("max_attempts", 5),
                timeout_s=spec.get("timeout_s", spec.get("timeout", 300)),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400,
                                detail={"code": "bad_task", "message": str(exc)}) from exc
    try:
        graph.levels()  # raises ValueError on cycle / unknown dep
    except ValueError as exc:
        raise HTTPException(status_code=400,
                            detail={"code": "dependency_cycle",
                                    "message": str(exc)}) from exc
    return graph


# ---------------------------------------------------------------------------
# endpoints
# ---------------------------------------------------------------------------

@router.post("/{project_id}/workflows", status_code=status.HTTP_201_CREATED)
def create_workflow(project_id: str, payload: dict = Body(default_factory=dict),
                    user: dict = Depends(get_current_user)):
    """Validate a task DAG and persist it (PENDING) with PENDING tasks."""
    kind = str(payload.get("kind") or "factory").strip()[:60] or "factory"
    graph = _build_graph(payload.get("tasks"))
    with dbmod.get_db() as conn:
        project = _scoped_project(conn, project_id, user)
        org_id = str(project["org_id"])
    wf = WorkflowEngine().create(project_id, org_id, graph, kind=kind)
    with dbmod.get_db() as conn:
        _scoped_project(conn, project_id, user)
        _audit(conn, org_id, str(user["id"]), "workflow.create", str(wf["id"]),
               {"kind": kind, "tasks": len(wf.get("tasks", []))})
    _emit(project_id, "workflow.created",
          {"workflow_id": str(wf["id"]), "kind": kind})
    return wf


@router.get("/{project_id}/workflows")
def list_workflows(project_id: str,
                   limit: int = Query(default=50, ge=1, le=200),
                   offset: int = Query(default=0, ge=0),
                   user: dict = Depends(get_current_user)):
    """Paginated durable workflows for a project."""
    limit, offset = _clamp_page(limit, offset)
    with dbmod.get_db() as conn:
        _scoped_project(conn, project_id, user)
        total = conn.execute(
            "SELECT COUNT(*) AS n FROM wf_workflows WHERE project_id = ?",
            (project_id,),
        ).fetchone()
        rows = conn.execute(
            "SELECT * FROM wf_workflows WHERE project_id = ?"
            " ORDER BY created_at DESC LIMIT ? OFFSET ?",
            (project_id, limit, offset),
        ).fetchall()
        items = [dbmod.row_to_dict(r) for r in rows]
        return _page(items, int(total["n"]), limit, offset)


@router.get("/{project_id}/workflows/{workflow_id}")
def get_workflow(project_id: str, workflow_id: str,
                 user: dict = Depends(get_current_user)):
    """Fetch one workflow with tasks + topological levels."""
    with dbmod.get_db() as conn:
        _scoped_project(conn, project_id, user)
    try:
        return _get_workflow(project_id, workflow_id)
    except KeyError as exc:
        raise HTTPException(status_code=404,
                            detail={"code": "not_found",
                                    "message": "Workflow not found"}) from exc


@router.post("/{project_id}/workflows/{workflow_id}/start")
def start_workflow(project_id: str, workflow_id: str,
                   user: dict = Depends(get_current_user)):
    """Execute ready levels synchronously (default handler completes tasks)."""
    with dbmod.get_db() as conn:
        project = _scoped_project(conn, project_id, user)
        org_id = str(project["org_id"])
    try:
        wf = _get_workflow(project_id, workflow_id)
    except KeyError as exc:
        raise HTTPException(status_code=404,
                            detail={"code": "not_found",
                                    "message": "Workflow not found"}) from exc
    if str(wf.get("status") or "") == "CANCELLED":
        raise HTTPException(status_code=409,
                            detail={"code": "workflow_cancelled",
                                    "message": "Workflow is cancelled"})
    out = WorkflowEngine().start(workflow_id)
    with dbmod.get_db() as conn:
        _audit(conn, org_id, str(user["id"]), "workflow.start", workflow_id,
               {"status": out.get("status")})
    _emit(project_id, "workflow.started",
          {"workflow_id": workflow_id, "status": out.get("status")})
    return out


@router.post("/{project_id}/workflows/{workflow_id}/retry")
def retry_workflow(project_id: str, workflow_id: str,
                   payload: dict = Body(default_factory=dict),
                   user: dict = Depends(get_current_user)):
    """Retry one failed task (``{"task_id": ...}``) or all failed tasks."""
    task_id = payload.get("task_id")
    with dbmod.get_db() as conn:
        project = _scoped_project(conn, project_id, user)
        org_id = str(project["org_id"])
    try:
        _get_workflow(project_id, workflow_id)
    except KeyError as exc:
        raise HTTPException(status_code=404,
                            detail={"code": "not_found",
                                    "message": "Workflow not found"}) from exc
    try:
        out = WorkflowEngine().retry_task(workflow_id,
                                          str(task_id) if task_id else None)
    except KeyError as exc:
        raise HTTPException(status_code=404,
                            detail={"code": "not_found", "message": str(exc)}) from exc
    with dbmod.get_db() as conn:
        _audit(conn, org_id, str(user["id"]), "workflow.retry", workflow_id,
               {"task_id": str(task_id) if task_id else "all",
                "status": out.get("status")})
    _emit(project_id, "workflow.retried",
          {"workflow_id": workflow_id, "task_id": str(task_id) if task_id else "all"})
    return out


@router.post("/{project_id}/workflows/{workflow_id}/cancel")
def cancel_workflow(project_id: str, workflow_id: str,
                    user: dict = Depends(get_current_user)):
    """Cancel a workflow; non-terminal tasks become CANCELLED."""
    with dbmod.get_db() as conn:
        project = _scoped_project(conn, project_id, user)
        org_id = str(project["org_id"])
    try:
        out = WorkflowEngine().cancel(workflow_id)
    except KeyError as exc:
        raise HTTPException(status_code=404,
                            detail={"code": "not_found",
                                    "message": "Workflow not found"}) from exc
    if str(out.get("project_id") or "") != str(project_id):
        raise HTTPException(status_code=404,
                            detail={"code": "not_found", "message": "Workflow not found"})
    with dbmod.get_db() as conn:
        _audit(conn, org_id, str(user["id"]), "workflow.cancel", workflow_id, {})
    _emit(project_id, "workflow.cancelled", {"workflow_id": workflow_id})
    return out
