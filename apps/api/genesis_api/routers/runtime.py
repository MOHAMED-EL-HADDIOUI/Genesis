"""Execution runtime API: status probes + policy-gated runs with accounting."""
from __future__ import annotations

import sys
from pathlib import Path

from fastapi import APIRouter, Body, Depends, HTTPException

from genesis_api import db as dbmod
from genesis_api.security import assert_org_access, get_current_user

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from packages.runtime_exec import base as _base  # noqa: E402
from packages.runtime_exec import selector as _sel  # noqa: E402

router = APIRouter(prefix="/api/v1", tags=["runtime"])


@router.get("/runtime/status")
def runtime_status():
    """Probe k8s/docker/local; report selected default."""
    probes = _sel.probe_all()
    name, _ = _sel.select_runtime()
    return {"selected": name, "runtimes": probes}


def _scoped(conn, project_id: str, user: dict) -> dict:
    row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Project not found"})
    project = dbmod.row_to_dict(row)
    assert_org_access(user, str(project["org_id"]))
    return project


@router.post("/projects/{project_id}/runtime/run")
def runtime_run(project_id: str, payload: dict = Body(default_factory=dict),
                user: dict = Depends(get_current_user)):
    """Run a command in the selected runtime (120s cap, audited)."""
    runtime = str(payload.get("runtime") or "")
    if runtime not in ("", "local", "docker", "k8s", "kubernetes"):
        raise HTTPException(status_code=422, detail={"code": "bad_runtime", "message": "unknown runtime"})
    if runtime == "kubernetes":
        runtime = "k8s"
    try:
        spec = _base.RunSpec.from_dict({
            "image": payload.get("image") or "",
            "cmd": payload.get("cmd") or ["python", "-c", "print('ok')"],
            "work_files": payload.get("files") or {},
            "limits": {"timeout_s": min(int(payload.get("timeout_s", 120)), 120),
                       "memory_mb": int(payload.get("memory_mb", 512)),
                       "max_output_kb": 256},
            "network": payload.get("network") or {"mode": "disabled"},
            "labels": {"genesis-project": project_id[:32]}})
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(status_code=422, detail={"code": "bad_spec", "message": "invalid run spec"})
    if not spec.cmd or len(spec.cmd) > 20:
        raise HTTPException(status_code=422, detail={"code": "bad_cmd", "message": "cmd must be a 1-20 item list"})
    with dbmod.get_db() as conn:
        project = _scoped(conn, project_id, user)
        org_id = str(project["org_id"])
        try:
            name, rt = _sel.select_runtime(prefer=runtime)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail={"code": "bad_runtime", "message": str(exc)[:200]})
        try:
            res = rt.run(spec)
        except _base.PolicyDeniedError as exc:
            raise HTTPException(status_code=403, detail={"code": exc.code, "message": str(exc)[:300]})
        except _base.UnavailableError as exc:
            raise HTTPException(status_code=409, detail={"code": "runtime_unavailable", "message": str(exc)[:300]})
        rid = _base.record_runtime_run(conn, org_id, project_id, name, spec, res,
                                       "ok" if res.exit_code == 0 else "failed")
        conn.execute(
            "INSERT INTO audit_logs(id, org_id, actor_id, action, entity, entity_id, meta_json,"
            " request_id, created_at) VALUES (?,?,?,?,?,?,'{}','',?)",
            (dbmod.gen_id(), org_id, str(user["id"]), "runtime.run", "project", project_id, dbmod.now_iso()))
    return {"project_id": project_id, "runtime": name, "run_id": rid,
            "exit_code": res.exit_code, "stdout": res.stdout[-4000:], "stderr": res.stderr[-2000:],
            "timed_out": res.timed_out, "network": {"mode": spec.network.mode}, "usage": res.usage}
