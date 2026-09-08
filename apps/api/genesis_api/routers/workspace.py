"""Isolated project workspaces + autonomous repair + workspace intel (v2).

Tenant-scoped endpoints over a per-project workspace directory. Mutating
calls (create/run/repair) write audit rows. Repair runtime is capped at
120s per request.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status

from genesis_api import db as dbmod
from genesis_api.security import assert_org_access, get_current_user

router = APIRouter(prefix="/api/v1/projects", tags=["workspace"])

REPAIR_BUDGET_S = 120

try:
    from packages.workspace import (  # type: ignore
        classify as _cls,
        fixloop as _fix,
        impact as _impact,
        intel2 as _intel,
        manager as _mgr,
    )
except ImportError:  # `<root>/packages` itself on sys.path (see main.py)
    from workspace import (  # type: ignore
        classify as _cls,
        fixloop as _fix,
        impact as _impact,
        intel2 as _intel,
        manager as _mgr,
    )


def _workspace_base() -> Path:
    d = Path.cwd() / "workspaces"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _fixtures_dir() -> Path | None:
    for cand in (Path.cwd() / "fixtures",
                 Path(__file__).resolve().parents[4] / "fixtures"):
        if cand.is_dir():
            return cand
    return None


def _manager() -> Any:
    return _mgr.WorkspaceManager(_workspace_base())


def _scoped(conn, project_id: str, user: dict) -> dict:
    row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "not_found",
                                                     "message": "Project not found"})
    project = dbmod.row_to_dict(row)
    assert_org_access(user, str(project["org_id"]))
    return project


def _audit(conn, org_id: str, actor_id: str, action: str, project_id: str,
           meta: dict[str, Any] | None = None, request_id: str = "") -> None:
    conn.execute(
        "INSERT INTO audit_logs(id, org_id, actor_id, action, entity, entity_id,"
        " meta_json, request_id, created_at) VALUES (?, ?, ?, ?, 'project', ?, ?, ?, ?)",
        (dbmod.gen_id(), org_id, actor_id, action, project_id,
         json.dumps(meta or {}, separators=(",", ":")), request_id, dbmod.now_iso()),
    )


def _resolve_source(source: str) -> str:
    s = str(source or "greenfield").strip() or "greenfield"
    if s.startswith("fixture:"):
        name = s.split(":", 1)[1].strip().strip("/\\")
        base = _fixtures_dir()
        if base is None or not (base / name).is_dir():
            raise HTTPException(status_code=422, detail={"code": "unknown_fixture",
                                                         "message": f"Unknown fixture: {name}"})
        return f"fixture:{name}"
    if s != "greenfield" and not Path(s).is_dir():
        raise HTTPException(status_code=422, detail={"code": "bad_source",
                                                     "message": "source must be 'greenfield', "
                                                     "'fixture:<name>', or an existing path"})
    return s


@router.post("/{project_id}/workspace", status_code=status.HTTP_201_CREATED)
def workspace_create(project_id: str, payload: dict = Body(default_factory=dict),
                     user: dict = Depends(get_current_user)):
    """Create (or re-seed) the project's isolated workspace."""
    source = _resolve_source(str(payload.get("source") or "greenfield"))
    with dbmod.get_db() as conn:
        project = _scoped(conn, project_id, user)
        mgr = _manager()
        try:
            res = mgr.create(project_id, source)
        except (ValueError, FileNotFoundError) as exc:
            raise HTTPException(status_code=422, detail={"code": "bad_source",
                                                         "message": str(exc)[:300]})
        _audit(conn, str(project["org_id"]), str(user.get("id") or user.get("sub") or "user"),
               "workspace.create", project_id, {"source": source})
    return {"project_id": project_id, "source": source, "files": res["files"], "dirs": res["dirs"]}


@router.get("/{project_id}/workspace")
def workspace_list(project_id: str, path: str = Query(default=""),
                   user: dict = Depends(get_current_user)):
    """List files in the project's workspace."""
    with dbmod.get_db() as conn:
        _scoped(conn, project_id, user)
        files = _manager().list(project_id, path or "")
    return {"project_id": project_id, "files": files}


@router.post("/{project_id}/workspace/run")
def workspace_run(project_id: str, payload: dict = Body(default_factory=dict),
                  user: dict = Depends(get_current_user)):
    """Run a command inside the workspace sandbox."""
    cmd = payload.get("cmd")
    if not isinstance(cmd, (list, str)) or not cmd:
        raise HTTPException(status_code=422, detail={"code": "bad_command",
                                                     "message": "Body {cmd: [...]} is required"})
    try:
        timeout = max(1, min(int(payload.get("timeout", 60)), 120))
    except (TypeError, ValueError):
        timeout = 60
    with dbmod.get_db() as conn:
        project = _scoped(conn, project_id, user)
        res = _manager().run(project_id, list(cmd) if isinstance(cmd, list) else str(cmd),
                             timeout=timeout)
        _audit(conn, str(project["org_id"]), str(user.get("id") or user.get("sub") or "user"),
               "workspace.run", project_id, {"cmd": cmd if isinstance(cmd, list) else cmd[:200]})
    return {"project_id": project_id, **res}


@router.post("/{project_id}/repair")
def workspace_repair(project_id: str, payload: dict = Body(default_factory=dict),
                     user: dict = Depends(get_current_user)):
    """Run the bounded FixLoop against a failing command; returns evidence."""
    failing_cmd = payload.get("failing_cmd")
    if not isinstance(failing_cmd, (list, str)) or not failing_cmd:
        raise HTTPException(status_code=422, detail={"code": "bad_command",
                                                     "message": "Body {failing_cmd: [...]} is required"})
    phase = str(payload.get("phase") or "test")[:40]
    started = time.monotonic()
    with dbmod.get_db() as conn:
        project = _scoped(conn, project_id, user)
        mgr = _manager()
        if not mgr.source_dir(project_id).is_dir():
            raise HTTPException(status_code=404, detail={"code": "no_workspace",
                                                         "message": "Create the workspace first"})
        loop = _fix.FixLoop(max_attempts=5, timeout_s=30)
        res = loop.repair(mgr, list(failing_cmd) if isinstance(failing_cmd, list) else str(failing_cmd),
                          {"project_id": project_id, "phase": phase,
                           "agent": "backend-agent", "task": "repair"},
                          budget_s=REPAIR_BUDGET_S)
        elapsed = round(time.monotonic() - started, 2)
        _audit(conn, str(project["org_id"]), str(user.get("id") or user.get("sub") or "user"),
               "workspace.repair", project_id,
               {"fixed": res["fixed"], "attempts": res["attempts"],
                "status": res["status"], "elapsed_s": elapsed})
    res["elapsed_s"] = elapsed
    return {"project_id": project_id, **res}


@router.get("/{project_id}/impact")
def workspace_impact(project_id: str, path: str = Query(default="app.py"),
                     user: dict = Depends(get_current_user)):
    """Minimal test set affected by changing ``path``."""
    with dbmod.get_db() as conn:
        _scoped(conn, project_id, user)
        src = _manager().source_dir(project_id)
        if not src.is_dir():
            raise HTTPException(status_code=404, detail={"code": "no_workspace",
                                                         "message": "Create the workspace first"})
        res = _impact.TestImpactAnalyzer(src).analyze(path or "app.py")
    return {"project_id": project_id, **res}


@router.get("/{project_id}/intel2/symbols")
def intel2_symbols(project_id: str, name: str = Query(default=""),
                   user: dict = Depends(get_current_user)):
    """Locate where symbol ``name`` is implemented."""
    if not name.strip():
        raise HTTPException(status_code=422, detail={"code": "query_required",
                                                     "message": "Query ?name= is required"})
    with dbmod.get_db() as conn:
        _scoped(conn, project_id, user)
        src = _manager().source_dir(project_id)
        if not src.is_dir():
            raise HTTPException(status_code=404, detail={"code": "no_workspace",
                                                         "message": "Create the workspace first"})
        found = _intel.where_implemented(src, name.strip())
    if found is None:
        raise HTTPException(status_code=404, detail={"code": "not_found",
                                                     "message": f"Symbol not found: {name}"})
    return {"project_id": project_id, "name": name.strip(), "symbol": found}


@router.get("/{project_id}/intel2/callers")
def intel2_callers(project_id: str, name: str = Query(default=""),
                   user: dict = Depends(get_current_user)):
    """List callers of symbol ``name``."""
    if not name.strip():
        raise HTTPException(status_code=422, detail={"code": "query_required",
                                                     "message": "Query ?name= is required"})
    with dbmod.get_db() as conn:
        _scoped(conn, project_id, user)
        src = _manager().source_dir(project_id)
        if not src.is_dir():
            raise HTTPException(status_code=404, detail={"code": "no_workspace",
                                                         "message": "Create the workspace first"})
        callers = _intel.callers_of(src, name.strip())
    return {"project_id": project_id, "name": name.strip(), "callers": callers}


@router.get("/{project_id}/intel2/breaks")
def intel2_breaks(project_id: str, path: str = Query(default=""),
                  user: dict = Depends(get_current_user)):
    """What breaks if ``path`` changes (reverse deps + affected tests)."""
    if not path.strip():
        raise HTTPException(status_code=422, detail={"code": "query_required",
                                                     "message": "Query ?path= is required"})
    with dbmod.get_db() as conn:
        _scoped(conn, project_id, user)
        src = _manager().source_dir(project_id)
        if not src.is_dir():
            raise HTTPException(status_code=404, detail={"code": "no_workspace",
                                                         "message": "Create the workspace first"})
        res = _intel.what_breaks(src, path.strip())
    return {"project_id": project_id, **res}
