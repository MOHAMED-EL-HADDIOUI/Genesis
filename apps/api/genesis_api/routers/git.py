"""Project-scoped Git integration: every AI modification traceable to agent/task.

Operates on the project's generated-files directory
(``generated_projects/<id>/``), auto-created on first use. All mutating
calls write an audit row with agent + message.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, status

from genesis_api import db as dbmod
from genesis_api.security import assert_org_access, get_current_user

router = APIRouter(prefix="/api/v1/projects", tags=["git"])


def _gitmod():
    try:
        from packages.git import integration as m  # type: ignore
        return m
    except Exception:
        pass
    try:
        from git import integration as m2  # type: ignore
        return m2
    except Exception:
        return None


def _project_dir(project_id: str) -> Path:
    here = Path.cwd()
    candidates = [
        here / "generated_projects" / project_id,
        here.parent / "generated_projects" / project_id,
        Path(__file__).resolve().parents[3] / "generated_projects" / project_id,
    ]
    for c in candidates:
        if c.is_dir():
            return c
    d = candidates[0]
    d.mkdir(parents=True, exist_ok=True)
    return d


def _scoped_project_id(conn, project_id: str, user: dict) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Project not found"})
    project = dbmod.row_to_dict(row)
    assert_org_access(user, str(project["org_id"]))
    return project


@router.get("/{project_id}/git/diff")
def git_diff(project_id: str, user: dict = Depends(get_current_user)):
    """Diff of the project's generated files against HEAD."""
    with dbmod.get_db() as conn:
        _scoped_project_id(conn, project_id, user)
    d = _project_dir(project_id)
    m = _gitmod()
    if m is None:
        raise HTTPException(status_code=500, detail={"code": "git_unavailable", "message": "git integration missing"})
    return {"project_id": project_id, "dir": str(d), **m.diff(str(d))}


@router.get("/{project_id}/git/log")
def git_log(project_id: str, n: int = 20, user: dict = Depends(get_current_user)):
    """Recent commits touching the project's generated files."""
    with dbmod.get_db() as conn:
        _scoped_project_id(conn, project_id, user)
    d = _project_dir(project_id)
    m = _gitmod()
    if m is None:
        raise HTTPException(status_code=500, detail={"code": "git_unavailable", "message": "git integration missing"})
    return {"project_id": project_id, **m.log(str(d), n)}


@router.post("/{project_id}/git/commit", status_code=status.HTTP_201_CREATED)
def git_commit(
    project_id: str,
    payload: dict = Body(default_factory=dict),
    user: dict = Depends(get_current_user),
):
    """Commit generated files as an agent (message + agent recorded, audited)."""
    message = str(payload.get("message") or "factory checkpoint").strip()[:300]
    agent = str(payload.get("agent") or "deployment-agent").strip()[:80] or "deployment-agent"
    with dbmod.get_db() as conn:
        project = _scoped_project_id(conn, project_id, user)
        org_id = str(project["org_id"])
        d = _project_dir(project_id)
        try:  # best-effort repo init so first commit works anywhere
            subprocess.run(["git", "init"], cwd=str(d), capture_output=True, timeout=30)
        except Exception:
            pass
        m = _gitmod()
        if m is None:
            raise HTTPException(status_code=500, detail={"code": "git_unavailable", "message": "git integration missing"})
        res = m.commit_as_agent(str(d), message, agent)
        conn.execute(
            "INSERT INTO audit_logs(id, org_id, actor_id, action, entity, entity_id,"
            " meta_json, request_id, created_at) VALUES (?, ?, ?, 'git.commit', 'project', ?, '{}', '', ?)",
            (dbmod.gen_id(), org_id, f"agent:{agent}", project_id, dbmod.now_iso()),
        )
    return {"project_id": project_id, "agent": agent, **res}
