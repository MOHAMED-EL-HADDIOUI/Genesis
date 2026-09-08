"""Knowledge endpoints: timeline, trace, ADRs, SBOM, builds, memory, vulns, incidents.

Additive B4 workstream router — no existing route is modified. All
endpoints are auth-required and tenant-scoped through the parent project
row. Seed writes (trace items, manual/seed ADRs) only ever INSERT rows
from this router's own code paths; ``factory.py`` is untouched.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status

from genesis_api import db as dbmod
from genesis_api import events as eventbus
from genesis_api.security import assert_org_access, get_current_user

try:  # repo-root layout (pytest): `packages.*` is importable
    from packages.knowledge import adr as _adr
    from packages.knowledge import incidents as _inc
    from packages.knowledge import memory as _mem
    from packages.knowledge import timeline as _tline
    from packages.knowledge import trace as _trace
    from packages.security import redact as _redact
    from packages.security import sbom as _sbom
    from packages.security import vuln as _vuln
except Exception:  # server layout: `<root>/packages` itself is on sys.path
    from knowledge import adr as _adr  # type: ignore
    from knowledge import incidents as _inc  # type: ignore
    from knowledge import memory as _mem  # type: ignore
    from knowledge import timeline as _tline  # type: ignore
    from knowledge import trace as _trace  # type: ignore
    from security import redact as _redact  # type: ignore
    from security import sbom as _sbom  # type: ignore
    from security import vuln as _vuln  # type: ignore

router = APIRouter(prefix="/api/v1/projects", tags=["knowledge"])

_FAILED_DEPLOY = ("failed", "rolled_back")


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _ensure_v03(conn) -> None:
    """Create B4 tables when the 003 migration has not run yet (additive)."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS sboms (id TEXT PRIMARY KEY, org_id TEXT NOT NULL,"
        " project_id TEXT NOT NULL, format TEXT NOT NULL DEFAULT 'genesis-sbom-1',"
        " doc_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL)")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS builds (id TEXT PRIMARY KEY, org_id TEXT NOT NULL,"
        " project_id TEXT NOT NULL, commit_sha TEXT NOT NULL DEFAULT '',"
        " toolchain TEXT NOT NULL DEFAULT '', artifact_hash TEXT NOT NULL DEFAULT '',"
        " meta_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL)")
    _vuln._ensure_issue_cols(conn)
    for mod in (_adr, _inc, _mem, _tline, _trace):
        ensure = getattr(mod, "_ensure", None)
        if callable(ensure):
            try:
                ensure(conn)
            except Exception:
                pass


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


def _audit(conn, org_id: str, actor_id: str, action: str, entity: str,
           entity_id: str, meta: dict[str, Any] | None = None) -> None:
    conn.execute(
        "INSERT INTO audit_logs(id, org_id, actor_id, action, entity, entity_id,"
        " meta_json, request_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (dbmod.gen_id(), org_id, actor_id, action, entity, entity_id,
         json.dumps(_redact.sanitize_event(meta or {}), separators=(",", ":")),
         "", dbmod.now_iso()),
    )


# ---------------------------------------------------------------------------
# timeline + trace
# ---------------------------------------------------------------------------

@router.get("/{id}/timeline")
def get_timeline(id: str, limit: int = Query(default=50, ge=1, le=200),
                 user: dict = Depends(get_current_user)):
    """Newest-first timeline (audit + deployments + tests + incidents + approvals)."""
    with dbmod.get_db() as conn:
        _ensure_v03(conn)
        _scoped_project(conn, id, user)
        return {"project_id": id, "items": _tline.timeline(conn, id, limit)}


@router.get("/{id}/trace")
def get_trace(id: str, req: str | None = Query(default=None),
              user: dict = Depends(get_current_user)):
    """Trace graph for the project (optionally one ``req``) plus answers."""
    with dbmod.get_db() as conn:
        _ensure_v03(conn)
        project = _scoped_project(conn, id, user)
        graph = _trace.query(conn, id, req)
        out: dict[str, Any] = {"project_id": id, "graph": graph}
        if req:
            out["implementation"] = _trace.answer_implementation(req, graph)
            out["tests"] = _trace.answer_tests(req, graph)

            def _lookup(rid: str) -> dict[str, Any]:
                row = conn.execute(
                    "SELECT id, environment, status, version FROM deployments"
                    " WHERE project_id = ? ORDER BY created_at DESC LIMIT 1",
                    (id,),
                ).fetchone()
                return dbmod.row_to_dict(row) if row else {}

            out["deployment"] = _trace.answer_deployment(req, _lookup, graph)
        return out


@router.post("/{id}/trace", status_code=status.HTTP_201_CREATED)
def seed_trace_items(id: str, payload: dict = Body(default_factory=dict),
                     user: dict = Depends(get_current_user)):
    """Seed trace links (INSERT-only from this router's own path)."""
    items = payload.get("items") or []
    if not isinstance(items, list) or not items:
        raise HTTPException(status_code=422, detail={"code": "items_required",
                                                     "message": "items[] is required"})
    with dbmod.get_db() as conn:
        _ensure_v03(conn)
        project = _scoped_project(conn, id, user)
        rows = _trace.seed_trace(conn, str(project["org_id"]), id, items)
        _audit(conn, str(project["org_id"]), str(user["id"]), "trace.seed",
               "project", id, {"count": len(rows)})
    return {"project_id": id, "seeded": len(rows)}


# ---------------------------------------------------------------------------
# ADRs
# ---------------------------------------------------------------------------

@router.get("/{id}/adrs")
def list_adrs(id: str, user: dict = Depends(get_current_user)):
    """List ADRs for a project (does NOT auto-seed; use POST …/adrs/seed)."""
    with dbmod.get_db() as conn:
        _ensure_v03(conn)
        _scoped_project(conn, id, user)
        return {"project_id": id, "items": _adr.list_adrs(conn, id)}


@router.post("/{id}/adrs/seed", status_code=status.HTTP_201_CREATED)
def seed_adrs(id: str, user: dict = Depends(get_current_user)):
    """Idempotently seed the 0001/0002 default ADRs (INSERT-only)."""
    with dbmod.get_db() as conn:
        _ensure_v03(conn)
        project = _scoped_project(conn, id, user)
        rows = _adr.seed_default_adrs(conn, str(project["org_id"]), id)
        _audit(conn, str(project["org_id"]), str(user["id"]), "adr.seed",
               "project", id, {"nums": [r["num"] for r in rows]})
    return {"project_id": id, "items": rows}


@router.post("/{id}/adrs", status_code=status.HTTP_201_CREATED)
def create_adr(id: str, payload: dict = Body(default_factory=dict),
               user: dict = Depends(get_current_user)):
    """Record a manual ADR."""
    title = str(payload.get("title") or "").strip()
    if not title:
        raise HTTPException(status_code=422, detail={"code": "title_required",
                                                     "message": "ADR title is required"})
    with dbmod.get_db() as conn:
        _ensure_v03(conn)
        project = _scoped_project(conn, id, user)
        num = str(payload.get("num") or "").strip()
        if not num:
            existing = _adr.list_adrs(conn, id)
            num = f"{len(existing) + 1:04d}"
        row = _adr.write_adr(
            conn, str(project["org_id"]), id, num, title,
            context=str(payload.get("context") or ""),
            decision=str(payload.get("decision") or ""),
            alternatives=str(payload.get("alternatives") or ""),
            reasoning=str(payload.get("reasoning") or ""),
            consequences=str(payload.get("consequences") or ""),
            agent=str(payload.get("agent") or str(user.get("id") or ""))[:120],
            evidence=str(payload.get("evidence") or "")[:2000],
        )
        _audit(conn, str(project["org_id"]), str(user["id"]), "adr.create",
               "adr", row["id"], {"project_id": id, "num": num})
    return row


@router.get("/{id}/adrs/{num}/markdown")
def render_adr(id: str, num: str, user: dict = Depends(get_current_user)):
    """Render one ADR as markdown."""
    with dbmod.get_db() as conn:
        _ensure_v03(conn)
        _scoped_project(conn, id, user)
        for row in _adr.list_adrs(conn, id):
            if str(row.get("num")) == str(num):
                return {"project_id": id, "num": num,
                        "markdown": _adr.render_markdown(row)}
    raise HTTPException(status_code=404, detail={"code": "not_found",
                                                 "message": "ADR not found"})


# ---------------------------------------------------------------------------
# SBOM + builds
# ---------------------------------------------------------------------------

@router.get("/{id}/sbom")
def get_sbom(id: str, user: dict = Depends(get_current_user)):
    """Build an SBOM from the project's files table and persist the doc."""
    with dbmod.get_db() as conn:
        _ensure_v03(conn)
        project = _scoped_project(conn, id, user)
        org_id = str(project["org_id"])
        rows = conn.execute(
            "SELECT path, content_text FROM files WHERE project_id = ? ORDER BY path ASC",
            (id,),
        ).fetchall()
        doc = _sbom.build_sbom(
            [{"path": r["path"], "content": r["content_text"] or ""} for r in rows])
        sbom_id = dbmod.gen_id()
        conn.execute(
            "INSERT INTO sboms(id, org_id, project_id, format, doc_json, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (sbom_id, org_id, id, doc["format"],
             json.dumps(doc, separators=(",", ":"))[:200000], dbmod.now_iso()),
        )
        _audit(conn, org_id, str(user["id"]), "sbom.build", "sbom", sbom_id,
               {"project_id": id,
                "components": len(doc["components"])})
    eventbus.publish(org_id, "sbom.built", {"project_id": id, "sbom_id": sbom_id})
    return {"project_id": id, "sbom_id": sbom_id, **doc}


@router.get("/{id}/builds")
def list_builds(id: str, limit: int = Query(default=50, ge=1, le=200),
                user: dict = Depends(get_current_user)):
    """List build attestations for a project (newest first)."""
    with dbmod.get_db() as conn:
        _ensure_v03(conn)
        _scoped_project(conn, id, user)
        rows = conn.execute(
            "SELECT * FROM builds WHERE project_id = ? ORDER BY created_at DESC LIMIT ?",
            (id, limit),
        ).fetchall()
        return {"project_id": id,
                "items": [dbmod.row_to_dict(r) for r in rows]}


@router.post("/{id}/builds", status_code=status.HTTP_201_CREATED)
def create_build(id: str, payload: dict = Body(default_factory=dict),
                 user: dict = Depends(get_current_user)):
    """Record a factory-independent build attestation."""
    with dbmod.get_db() as conn:
        _ensure_v03(conn)
        project = _scoped_project(conn, id, user)
        org_id = str(project["org_id"])
        bid = dbmod.gen_id()
        try:
            meta_json = json.dumps(payload.get("meta") or {}, default=str)
        except (TypeError, ValueError):
            meta_json = "{}"
        conn.execute(
            "INSERT INTO builds(id, org_id, project_id, commit_sha, toolchain,"
            " artifact_hash, meta_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (bid, org_id, id, str(payload.get("commit_sha") or "")[:120],
             str(payload.get("toolchain") or "")[:120],
             str(payload.get("artifact_hash") or "")[:128],
             meta_json, dbmod.now_iso()),
        )
        _audit(conn, org_id, str(user["id"]), "build.create", "build", bid,
               {"project_id": id})
    eventbus.publish(org_id, "build.created", {"project_id": id, "build_id": bid})
    return {"id": bid, "project_id": id}


# ---------------------------------------------------------------------------
# memory
# ---------------------------------------------------------------------------

@router.get("/{id}/memory")
def get_memory(id: str, scope: str = Query(default="project"),
               key: str | None = Query(default=None),
               agent: str | None = Query(default=None),
               user: dict = Depends(get_current_user)):
    """Fetch one memory ``key`` or the recent entries when ``key`` is omitted."""
    with dbmod.get_db() as conn:
        _ensure_v03(conn)
        project = _scoped_project(conn, id, user)
        org_id = str(project["org_id"])
        if scope not in _mem.VALID_SCOPES:
            raise HTTPException(status_code=422, detail={
                "code": "bad_scope",
                "message": f"scope must be one of {sorted(_mem.VALID_SCOPES)}"})
        if key:
            value = _mem.get(conn, key, scope=scope, org=org_id, project=id,
                             agent=agent or "")
            if value is None:
                raise HTTPException(status_code=404, detail={
                    "code": "not_found", "message": "Memory entry not found"})
            return {"project_id": id, "scope": scope, "key": key, "value": value}
        return {"project_id": id,
                "items": _mem.recent(conn, org=org_id, project=id)}


@router.post("/{id}/memory", status_code=status.HTTP_201_CREATED)
def put_memory(id: str, payload: dict = Body(default_factory=dict),
               user: dict = Depends(get_current_user)):
    """Store a scoped memory entry."""
    key = str(payload.get("key") or "").strip()
    if not key:
        raise HTTPException(status_code=422, detail={"code": "key_required",
                                                     "message": "key is required"})
    scope = str(payload.get("scope") or "project")
    with dbmod.get_db() as conn:
        _ensure_v03(conn)
        project = _scoped_project(conn, id, user)
        org_id = str(project["org_id"])
        try:
            entry = _mem.put(conn, key, str(payload.get("value") or ""),
                             scope=scope, org=org_id, project=id,
                             agent=str(payload.get("agent") or ""))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail={
                "code": "bad_memory", "message": str(exc)}) from exc
        _audit(conn, org_id, str(user["id"]), "memory.put", "memory", entry["id"],
               {"project_id": id, "scope": scope, "key": key})
    return entry


# ---------------------------------------------------------------------------
# vulns (issues mapped to the vuln model)
# ---------------------------------------------------------------------------

@router.get("/{id}/vulns")
def list_vulns(id: str, user: dict = Depends(get_current_user)):
    """List vulnerability findings (issues incl. confidence/evidence/cve/remediation)."""
    with dbmod.get_db() as conn:
        _ensure_v03(conn)
        _scoped_project(conn, id, user)
        return {"project_id": id, "items": _vuln.issues_for_project(conn, id)}


@router.post("/{id}/vulns/{iid}/status")
def set_vuln_status(id: str, iid: str, payload: dict = Body(default_factory=dict),
                    user: dict = Depends(get_current_user)):
    """Transition a finding through the vuln lifecycle statuses."""
    wanted = str(payload.get("status") or "")
    if wanted not in _vuln.VALID_STATUSES:
        raise HTTPException(status_code=422, detail={
            "code": "bad_status",
            "message": f"status must be one of {sorted(_vuln.VALID_STATUSES)}"})
    with dbmod.get_db() as conn:
        _ensure_v03(conn)
        project = _scoped_project(conn, id, user)
        row = conn.execute(
            "SELECT * FROM issues WHERE id = ? AND project_id = ?", (iid, id)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail={
                "code": "not_found", "message": "Finding not found"})
        out = _vuln.transition(conn, iid, wanted)
        _audit(conn, str(project["org_id"]), str(user["id"]), "vuln.transition",
               "issue", iid, {"project_id": id, "to": wanted})
    eventbus.publish(str(project["org_id"]), "vuln.transitioned",
                     {"project_id": id, "issue_id": iid, "status": wanted})
    return out


# ---------------------------------------------------------------------------
# incidents
# ---------------------------------------------------------------------------

@router.get("/{id}/incidents")
def list_incidents(id: str, user: dict = Depends(get_current_user)):
    """List incidents for a project (newest first, with event counts)."""
    with dbmod.get_db() as conn:
        _ensure_v03(conn)
        _scoped_project(conn, id, user)
        return {"project_id": id, "items": _inc.list_incidents(conn, id)}


@router.post("/{id}/incidents", status_code=status.HTTP_201_CREATED)
def create_incident(id: str, payload: dict = Body(default_factory=dict),
                    user: dict = Depends(get_current_user)):
    """Open an incident on a project."""
    title = str(payload.get("title") or "").strip()
    if not title:
        raise HTTPException(status_code=422, detail={"code": "title_required",
                                                     "message": "Incident title is required"})
    with dbmod.get_db() as conn:
        _ensure_v03(conn)
        project = _scoped_project(conn, id, user)
        org_id = str(project["org_id"])
        incident = _inc.open_incident(
            conn, org_id, id, title,
            severity=str(payload.get("severity") or "medium"),
            evidence=_redact.sanitize_error(str(payload.get("evidence") or ""))[:2000],
        )
        _audit(conn, org_id, str(user["id"]), "incident.open", "incident",
               incident["id"], {"project_id": id, "severity": incident["severity"]})
    eventbus.publish(org_id, "incident.opened",
                     {"project_id": id, "incident_id": incident["id"]})
    return incident


@router.post("/{id}/incidents/from-deployment", status_code=status.HTTP_201_CREATED)
def incident_from_deployment(id: str, payload: dict = Body(default_factory=dict),
                             user: dict = Depends(get_current_user)):
    """Open an incident from a failed/rolled-back deployment (the monitor hook).

    Additive alternative to editing ``deploys.py``: instead of hooking the
    advance-failure path in place, this endpoint reads the deployment's
    terminal status and opens a timeline-visible incident with the failure
    evidence attached.
    """
    dep_id = str(payload.get("deployment_id") or "").strip()
    if not dep_id:
        raise HTTPException(status_code=422, detail={
            "code": "deployment_required", "message": "deployment_id is required"})
    with dbmod.get_db() as conn:
        _ensure_v03(conn)
        project = _scoped_project(conn, id, user)
        org_id = str(project["org_id"])
        try:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(deployments)").fetchall()}
        except Exception:
            cols = set()
        if not cols:
            raise HTTPException(status_code=404, detail={
                "code": "not_found", "message": "Deployment not found"})
        row = conn.execute(
            "SELECT * FROM deployments WHERE id = ? AND project_id = ?",
            (dep_id, id)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail={
                "code": "not_found", "message": "Deployment not found"})
        dep = dbmod.row_to_dict(row)
        if str(dep.get("status")) not in _FAILED_DEPLOY:
            raise HTTPException(status_code=409, detail={
                "code": "deployment_not_failed",
                "message": f"Deployment is {dep.get('status')}, not failed/rolled_back"})
        evidence = (f"deployment {dep_id} environment={dep.get('environment', '')}"
                    f" status={dep.get('status')} version={dep.get('version', '')}")
        incident = _inc.open_incident(
            conn, org_id, id,
            f"Deployment {str(dep.get('status'))}: {dep.get('environment', '')}",
            severity="high", evidence=evidence)
        _inc.add_event(conn, incident["id"], kind="deployment",
                       message=evidence[:2000])
        _audit(conn, org_id, str(user["id"]), "incident.open", "incident",
               incident["id"], {"project_id": id, "from_deployment": dep_id})
    eventbus.publish(org_id, "incident.opened",
                     {"project_id": id, "incident_id": incident["id"],
                      "from_deployment": dep_id})
    return incident


@router.post("/{id}/incidents/{iid}/resolve")
def resolve_incident(id: str, iid: str, payload: dict = Body(default_factory=dict),
                     user: dict = Depends(get_current_user)):
    """Resolve an incident with diagnosis + resolution."""
    with dbmod.get_db() as conn:
        _ensure_v03(conn)
        project = _scoped_project(conn, id, user)
        row = conn.execute(
            "SELECT * FROM incidents WHERE id = ? AND project_id = ?", (iid, id)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail={
                "code": "not_found", "message": "Incident not found"})
        incident = _inc.resolve(
            conn, iid,
            diagnosis=_redact.sanitize_error(str(payload.get("diagnosis") or "")),
            resolution=_redact.sanitize_error(str(payload.get("resolution") or "")),
        )
        _audit(conn, str(project["org_id"]), str(user["id"]), "incident.resolve",
               "incident", iid, {"project_id": id})
    eventbus.publish(str(project["org_id"]), "incident.resolved",
                     {"project_id": id, "incident_id": iid})
    return incident
