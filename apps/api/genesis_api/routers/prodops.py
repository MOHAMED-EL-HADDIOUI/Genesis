"""Production operations (v0.4 C6): SLOs, canary, risk, migrations, backups,
releases/scorecard, lifecycle, debt, quality, postmortems, quotas.

Additive-only router — no existing route is modified. All endpoints are
auth-required and tenant-scoped through the parent project row. Mutations
write audit rows.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status

from genesis_api import db as dbmod
from genesis_api import events as eventbus
from genesis_api.security import assert_org_access, get_current_user

try:  # repo-root layout (pytest): `packages.*` is importable
    from packages.prodops import backup as _backup
    from packages.prodops import canary as _canary
    from packages.prodops import debt as _debt
    from packages.prodops import lifecycle as _lifecycle
    from packages.prodops import migrator as _migrator
    from packages.prodops import quality as _quality
    from packages.prodops import release as _release
    from packages.prodops import riskscore as _risk
    from packages.prodops import slo as _slo
    from packages.prodops import tracing as _tracing
except Exception:  # server layout: `<root>/packages` itself is on sys.path
    from prodops import backup as _backup  # type: ignore
    from prodops import canary as _canary  # type: ignore
    from prodops import debt as _debt  # type: ignore
    from prodops import lifecycle as _lifecycle  # type: ignore
    from prodops import migrator as _migrator  # type: ignore
    from prodops import quality as _quality  # type: ignore
    from prodops import release as _release  # type: ignore
    from prodops import riskscore as _risk  # type: ignore
    from prodops import slo as _slo  # type: ignore
    from prodops import tracing as _tracing  # type: ignore

router = APIRouter(prefix="/api/v1/projects", tags=["prodops"])

_POSTMORTEM_SECTIONS = ("Summary", "Timeline", "Impact", "Root Cause",
                        "Contributing Factors", "Detection", "Response",
                        "Resolution", "Action Items", "Lessons Learned")


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _ensure_all(conn) -> None:
    """Create prodops tables + 004 columns when migrations have not run."""
    for mod in (_slo, _canary, _backup, _quality, _release):
        ensure = getattr(mod, "_ensure", None)
        if callable(ensure):
            try:
                ensure(conn)
            except Exception:
                pass
    conn.execute(
        "CREATE TABLE IF NOT EXISTS quotas ("
        " id TEXT PRIMARY KEY, org_id TEXT NOT NULL,"
        " project_id TEXT NOT NULL DEFAULT '', scope TEXT NOT NULL DEFAULT 'project',"
        " kind TEXT NOT NULL DEFAULT 'llm', limit_value REAL NOT NULL DEFAULT 0,"
        " used_value REAL NOT NULL DEFAULT 0,"
        " created_at TEXT NOT NULL, updated_at TEXT NOT NULL)")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS postmortems ("
        " incident_id TEXT PRIMARY KEY, doc TEXT NOT NULL DEFAULT '')")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS approval_votes ("
        " id TEXT PRIMARY KEY, approval_id TEXT NOT NULL,"
        " approver TEXT NOT NULL DEFAULT '', decision TEXT NOT NULL DEFAULT 'pending',"
        " created_at TEXT NOT NULL)")
    for table, col, ddl in (("approvals", "quorum",
                             "ALTER TABLE approvals ADD COLUMN quorum"
                             " INTEGER NOT NULL DEFAULT 1"),
                            ("projects", "lifecycle",
                             "ALTER TABLE projects ADD COLUMN lifecycle"
                             " TEXT NOT NULL DEFAULT 'development'")):
        try:
            cols = {r[1] for r in conn.execute(
                f"PRAGMA table_info({table})").fetchall()}
        except sqlite3.Error:
            cols = set()
        if col not in cols:
            try:
                conn.execute(ddl)
            except sqlite3.Error:
                pass


def _scoped_project(conn, project_id: str, user: dict) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM projects WHERE id = ?",
                       (project_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail={"code": "not_found",
                                    "message": "Project not found"})
    project = dbmod.row_to_dict(row)
    assert_org_access(user, str(project["org_id"]))
    return project


def _audit(conn, org_id: str, actor_id: str, action: str, entity: str,
           entity_id: str, meta: dict[str, Any] | None = None) -> None:
    conn.execute(
        "INSERT INTO audit_logs(id, org_id, actor_id, action, entity, entity_id,"
        " meta_json, request_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (dbmod.gen_id(), org_id, actor_id, action, entity, entity_id,
         json.dumps(meta or {}, separators=(",", ":"), default=str), "",
         dbmod.now_iso()),
    )


def _project_files(conn, project_id: str,
                   paths: list[str] | None = None,
                   limit: int = 500) -> list[dict[str, str]]:
    try:
        if paths:
            rows = conn.execute(
                f"SELECT path, content_text FROM files WHERE project_id = ?"
                f" AND path IN ({','.join('?' * len(paths))})",
                (project_id, *paths)).fetchall()
        else:
            rows = conn.execute(
                "SELECT path, content_text FROM files WHERE project_id = ?"
                " ORDER BY path ASC LIMIT ?", (project_id, limit)).fetchall()
    except sqlite3.Error:
        return []
    return [{"path": r["path"], "content": r["content_text"] or ""}
            for r in rows]


# ---------------------------------------------------------------------------
# SLOs
# ---------------------------------------------------------------------------

@router.post("/{id}/slos", status_code=status.HTTP_201_CREATED)
def create_slo(id: str, payload: dict = Body(default_factory=dict),
               user: dict = Depends(get_current_user)):
    with dbmod.get_db() as conn:
        _ensure_all(conn)
        project = _scoped_project(conn, id, user)
        try:
            row = _slo.create(
                conn, str(project["org_id"]), id,
                str(payload.get("name") or ""),
                availability=float(payload.get("availability", 99.9)),
                latency_p95_ms=float(payload.get("latency_p95_ms",
                                                 payload.get("latency_p95", 500))),
                error_rate=float(payload.get("error_rate", 0.01)),
                window=str(payload.get("window") or "30d"))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail={
                "code": "bad_slo", "message": str(exc)}) from exc
        _audit(conn, str(project["org_id"]), str(user["id"]), "slo.create",
               "slo", row["id"], {"project_id": id})
    return row


@router.get("/{id}/slos")
def list_slos(id: str, user: dict = Depends(get_current_user)):
    with dbmod.get_db() as conn:
        _ensure_all(conn)
        _scoped_project(conn, id, user)
        return {"project_id": id, "items": _slo.list_for_project(conn, id)}


@router.get("/{id}/slos/{s}")
def get_slo(id: str, s: str, user: dict = Depends(get_current_user)):
    with dbmod.get_db() as conn:
        _ensure_all(conn)
        _scoped_project(conn, id, user)
        row = _slo.get(conn, s)
        if row is None or str(row.get("project_id")) != id:
            raise HTTPException(status_code=404, detail={
                "code": "not_found", "message": "SLO not found"})
        return row


@router.patch("/{id}/slos/{s}")
def patch_slo(id: str, s: str, payload: dict = Body(default_factory=dict),
              user: dict = Depends(get_current_user)):
    with dbmod.get_db() as conn:
        _ensure_all(conn)
        project = _scoped_project(conn, id, user)
        row = _slo.get(conn, s)
        if row is None or str(row.get("project_id")) != id:
            raise HTTPException(status_code=404, detail={
                "code": "not_found", "message": "SLO not found"})
        try:
            updated = _slo.update(conn, s, dict(payload or {}))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail={
                "code": "bad_slo", "message": str(exc)}) from exc
        _audit(conn, str(project["org_id"]), str(user["id"]), "slo.update",
               "slo", s, {"project_id": id})
    return updated


@router.delete("/{id}/slos/{s}")
def delete_slo(id: str, s: str, user: dict = Depends(get_current_user)):
    with dbmod.get_db() as conn:
        _ensure_all(conn)
        project = _scoped_project(conn, id, user)
        row = _slo.get(conn, s)
        if row is None or str(row.get("project_id")) != id:
            raise HTTPException(status_code=404, detail={
                "code": "not_found", "message": "SLO not found"})
        _slo.delete(conn, s)
        _audit(conn, str(project["org_id"]), str(user["id"]), "slo.delete",
               "slo", s, {"project_id": id})
    return {"deleted": s}


@router.post("/{id}/slos/{s}/evaluate")
def evaluate_slo(id: str, s: str, payload: dict = Body(default_factory=dict),
                 user: dict = Depends(get_current_user)):
    with dbmod.get_db() as conn:
        _ensure_all(conn)
        project = _scoped_project(conn, id, user)
        row = _slo.get(conn, s)
        if row is None or str(row.get("project_id")) != id:
            raise HTTPException(status_code=404, detail={
                "code": "not_found", "message": "SLO not found"})
        out = _slo.evaluate(dict(payload.get("measurements")
                                 or payload or {}), row)
        _audit(conn, str(project["org_id"]), str(user["id"]),
               "slo.evaluate", "slo", s,
               {"project_id": id, "met": out["met"]})
    return {"project_id": id, "slo_id": s, **out}


# ---------------------------------------------------------------------------
# canary
# ---------------------------------------------------------------------------

@router.post("/{id}/canary/advance")
def canary_advance(id: str, payload: dict = Body(default_factory=dict),
                   user: dict = Depends(get_current_user)):
    """Intelligent canary step (10→25→50→100), judged vs step-10 baseline."""
    dep_id = str(payload.get("deployment_id") or "").strip()
    if not dep_id:
        raise HTTPException(status_code=422, detail={
            "code": "deployment_required",
            "message": "deployment_id is required"})
    metrics = dict(payload.get("metrics") or {})
    with dbmod.get_db() as conn:
        _ensure_all(conn)
        project = _scoped_project(conn, id, user)
        org_id = str(project["org_id"])
        row = conn.execute("SELECT * FROM deployments WHERE id = ?"
                           " AND project_id = ?", (dep_id, id)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail={
                "code": "not_found", "message": "Deployment not found"})
        dep = dbmod.row_to_dict(row)
        trace_id = _tracing.new_trace({"project": id, "deployment": dep_id,
                                       "workflow": "canary",
                                       "agent": str(user.get("id") or "")})
        out = _canary.advance_canary(conn, dep_id, metrics)
        now = dbmod.now_iso()
        if out.get("verdict") == "abort":
            conn.execute("UPDATE deployments SET status = 'rolled_back',"
                         " finished_at = ? WHERE id = ?", (now, dep_id))
            out["rolled_back"] = True
        else:
            step = out.get("step")
            if step:
                try:
                    conn.execute("UPDATE deployments SET traffic_pct = ?"
                                 " WHERE id = ?", (int(step), dep_id))
                except sqlite3.Error:
                    pass
            if out.get("done"):
                conn.execute("UPDATE deployments SET status = 'healthy',"
                             " finished_at = ? WHERE id = ?", (now, dep_id))
            out["rolled_back"] = False
        out["trace_id"] = trace_id
        _audit(conn, org_id, str(user["id"]), "canary.advance", "deployment",
               dep_id, _tracing.inject(trace_id, {"project_id": id,
                                                  "verdict": out.get("verdict"),
                                                  "step": out.get("step")}))
    eventbus.publish(org_id, "canary.advanced",
                     {"project_id": id, "deployment_id": dep_id,
                      "verdict": out.get("verdict")})
    return out


# ---------------------------------------------------------------------------
# risk score
# ---------------------------------------------------------------------------

@router.post("/{id}/risk-score")
def risk_score(id: str, payload: dict = Body(default_factory=dict),
               user: dict = Depends(get_current_user)):
    change = dict(payload.get("change") or payload or {})
    with dbmod.get_db() as conn:
        _ensure_all(conn)
        project = _scoped_project(conn, id, user)
        org_id = str(project["org_id"])
        out = _risk.score(change)
        approval_id = None
        if out.get("approval_required") and out.get("approval"):
            ap = out["approval"]
            approval_id = dbmod.gen_id()
            try:
                conn.execute(
                    "INSERT INTO approvals(id, org_id, project_id, kind, title,"
                    " reason, risk, diff_text, evidence_json, requested_by,"
                    " approver, decision, decided_at, created_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', 'pending', '', ?)",
                    (approval_id, org_id, id, str(ap.get("kind") or "risk-gate"),
                     str(ap.get("title") or "Risk-gated change")[:300],
                     str(ap.get("reason") or "")[:2000],
                     str(out.get("band") or "high"), "",
                     json.dumps({"change": change,
                                 "score": out.get("score")},
                                default=str)[:8000],
                     str(user["id"]), dbmod.now_iso()),
                )
                try:
                    conn.execute("UPDATE approvals SET quorum = ? WHERE id = ?",
                                 (int(ap.get("quorum", 1)), approval_id))
                except sqlite3.Error:
                    pass
            except sqlite3.Error:
                approval_id = None
            out["approval_id"] = approval_id
        _audit(conn, org_id, str(user["id"]), "risk.score", "project", id,
               {"band": out.get("band"), "score": out.get("score")})
    return {"project_id": id, **out}


# ---------------------------------------------------------------------------
# migration analysis
# ---------------------------------------------------------------------------

@router.post("/{id}/migrations/analyze")
def analyze_migration(id: str, payload: dict = Body(default_factory=dict),
                      user: dict = Depends(get_current_user)):
    sql = str(payload.get("sql") or payload.get("sql_text") or "")
    if not sql.strip():
        raise HTTPException(status_code=422, detail={
            "code": "sql_required", "message": "sql is required"})
    with dbmod.get_db() as conn:
        _ensure_all(conn)
        project = _scoped_project(conn, id, user)
        out = _migrator.analyze_migration(sql)
        _audit(conn, str(project["org_id"]), str(user["id"]),
               "migration.analyze", "project", id,
               {"dangers": len(out["dangers"]),
                "approval_required": out["approval_required"]})
    return {"project_id": id, **out}


# ---------------------------------------------------------------------------
# backups
# ---------------------------------------------------------------------------

@router.post("/{id}/backups", status_code=status.HTTP_201_CREATED)
def create_backup(id: str, payload: dict = Body(default_factory=dict),
                  user: dict = Depends(get_current_user)):
    with dbmod.get_db() as conn:
        _ensure_all(conn)
        project = _scoped_project(conn, id, user)
        org_id = str(project["org_id"])
        paths = payload.get("paths")
        files = _project_files(
            conn, id, [str(p) for p in paths] if isinstance(paths, list) else None)
        db_path = None
        if payload.get("include_db"):
            try:
                cand = dbmod.resolve_db_path()
                import os as _os
                if cand != ":memory:" and _os.path.isfile(cand) and \
                        _os.path.getsize(cand) < 50 * 1024 * 1024:
                    db_path = cand
            except Exception:
                db_path = None
        row = _backup.backup_paths(conn, org_id, files,
                                   kind=str(payload.get("kind") or "database"),
                                   db_path=db_path)
        _audit(conn, org_id, str(user["id"]), "backup.create", "backup",
               row["id"], {"project_id": id, "files": len(files)})
    eventbus.publish(org_id, "backup.created",
                     {"project_id": id, "backup_id": row["id"]})
    return row


@router.post("/{id}/backups/{b}/restore-test")
def restore_test_backup(id: str, b: str,
                        payload: dict = Body(default_factory=dict),
                        user: dict = Depends(get_current_user)):
    with dbmod.get_db() as conn:
        _ensure_all(conn)
        project = _scoped_project(conn, id, user)
        try:
            out = _backup.restore_test(conn, b,
                                       str(payload.get("dest") or "") or None)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail={
                "code": "not_found", "message": str(exc)}) from exc
        except (FileNotFoundError, ValueError) as exc:
            raise HTTPException(status_code=409, detail={
                "code": "restore_failed", "message": str(exc)}) from exc
        _audit(conn, str(project["org_id"]), str(user["id"]),
               "backup.restore_test", "backup", b, {"project_id": id})
    return {"project_id": id, **out}


@router.get("/{id}/backups/report")
def backup_report(id: str, user: dict = Depends(get_current_user)):
    with dbmod.get_db() as conn:
        _ensure_all(conn)
        project = _scoped_project(conn, id, user)
        return {"project_id": id,
                **_backup.report(conn, str(project["org_id"]))}


# ---------------------------------------------------------------------------
# releases + scorecard
# ---------------------------------------------------------------------------

@router.get("/{id}/releases")
def list_releases(id: str, limit: int = Query(default=50, ge=1, le=200),
                  user: dict = Depends(get_current_user)):
    with dbmod.get_db() as conn:
        _ensure_all(conn)
        _scoped_project(conn, id, user)
        rows = conn.execute("SELECT * FROM releases WHERE project_id = ?"
                            " ORDER BY created_at DESC LIMIT ?",
                            (id, limit)).fetchall()
        return {"project_id": id,
                "items": [dbmod.row_to_dict(r) for r in rows]}


@router.post("/{id}/releases", status_code=status.HTTP_201_CREATED)
def create_release(id: str, payload: dict = Body(default_factory=dict),
                   user: dict = Depends(get_current_user)):
    with dbmod.get_db() as conn:
        _ensure_all(conn)
        project = _scoped_project(conn, id, user)
        org_id = str(project["org_id"])
        version = str(payload.get("version") or "").strip()
        if not version:
            prev = conn.execute("SELECT version FROM releases WHERE project_id = ?"
                                " ORDER BY created_at DESC LIMIT 1",
                                (id,)).fetchone()
            version = _release.bump_version(
                str(prev["version"]) if prev and prev["version"] else "v0.0.0",
                str(payload.get("bump") or "patch"))
        changelog = str(payload.get("changelog") or "")
        if not changelog and (payload.get("commits") or payload.get("issues")):
            changelog = _release.build_changelog(payload.get("commits"),
                                                 payload.get("issues"))
        row = _release.create_release(conn, org_id, id, version, changelog)
        _audit(conn, org_id, str(user["id"]), "release.create", "release",
               row["id"], {"project_id": id, "version": version})
    eventbus.publish(org_id, "release.created",
                     {"project_id": id, "release_id": row["id"]})
    return row


@router.post("/{id}/releases/{r}/publish")
def publish_release(id: str, r: str,
                    user: dict = Depends(get_current_user)):
    with dbmod.get_db() as conn:
        _ensure_all(conn)
        project = _scoped_project(conn, id, user)
        row = conn.execute("SELECT * FROM releases WHERE id = ?"
                           " AND project_id = ?", (r, id)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail={
                "code": "not_found", "message": "Release not found"})
        if str(row["status"]) == "published":
            raise HTTPException(status_code=409, detail={
                "code": "already_published",
                "message": "Release is already published"})
        out = _release.publish(conn, r)
        assert out is not None
        _audit(conn, str(project["org_id"]), str(user["id"]),
               "release.publish", "release", r, {"project_id": id})
    eventbus.publish(str(project["org_id"]), "release.published",
                     {"project_id": id, "release_id": r})
    return out


@router.get("/{id}/releases/{r}/evidence")
def release_evidence(id: str, r: str,
                     user: dict = Depends(get_current_user)):
    with dbmod.get_db() as conn:
        _ensure_all(conn)
        _scoped_project(conn, id, user)
        row = conn.execute("SELECT * FROM releases WHERE id = ?"
                           " AND project_id = ?", (r, id)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail={
                "code": "not_found", "message": "Release not found"})
        return {"project_id": id, "release_id": r,
                "evidence": _release.evidence_of(dbmod.row_to_dict(row))}


@router.get("/{id}/scorecard")
def get_scorecard(id: str, user: dict = Depends(get_current_user)):
    with dbmod.get_db() as conn:
        _ensure_all(conn)
        project = _scoped_project(conn, id, user)
        card = _release.scorecard(conn, id)
        md = _release.report_markdown(str(project.get("name") or id),
                                      "current", card)
    return {"project_id": id, "scorecard": card, "report": md}


# ---------------------------------------------------------------------------
# lifecycle
# ---------------------------------------------------------------------------

@router.post("/{id}/lifecycle")
def set_lifecycle(id: str, payload: dict = Body(default_factory=dict),
                  user: dict = Depends(get_current_user)):
    stage = str(payload.get("stage") or "").strip()
    if not stage:
        raise HTTPException(status_code=422, detail={
            "code": "stage_required", "message": "stage is required"})
    with dbmod.get_db() as conn:
        _ensure_all(conn)
        project = _scoped_project(conn, id, user)
        try:
            out = _lifecycle.set_stage(conn, id, stage)
        except ValueError as exc:
            msg = str(exc)
            code = status.HTTP_409_CONFLICT if "cannot skip" in msg else 422
            raise HTTPException(
                status_code=code,
                detail={"code": "bad_transition", "message": msg}) from exc
        _audit(conn, str(project["org_id"]), str(user["id"]),
               "lifecycle.transition", "project", id, out)
    eventbus.publish(str(project["org_id"]), "lifecycle.changed",
                     {"project_id": id, **out})
    return {"project_id": id, **out}


@router.get("/{id}/lifecycle")
def get_lifecycle(id: str, user: dict = Depends(get_current_user)):
    with dbmod.get_db() as conn:
        _ensure_all(conn)
        _scoped_project(conn, id, user)
        stage = _lifecycle.current(conn, id)
        return {"project_id": id, "stage": stage,
                **_lifecycle.allowed_moves(stage)}


# ---------------------------------------------------------------------------
# debt + health + doc-drift + change-intel
# ---------------------------------------------------------------------------

def _files_for_debt(conn, project_id: str) -> list[dict[str, str]]:
    return _project_files(conn, project_id)


@router.get("/{id}/debt")
def get_debt(id: str, user: dict = Depends(get_current_user)):
    with dbmod.get_db() as conn:
        _ensure_all(conn)
        _scoped_project(conn, id, user)
        return {"project_id": id,
                **_debt.detect(_files_for_debt(conn, id))}


@router.get("/{id}/health-index")
def get_health(id: str, user: dict = Depends(get_current_user)):
    with dbmod.get_db() as conn:
        _ensure_all(conn)
        _scoped_project(conn, id, user)
        files = _files_for_debt(conn, id)
        return {"project_id": id,
                "health": _debt.health_index(files),
                "file_count": len(files)}


@router.post("/{id}/doc-drift")
def post_doc_drift(id: str, payload: dict = Body(default_factory=dict),
                   user: dict = Depends(get_current_user)):
    with dbmod.get_db() as conn:
        _ensure_all(conn)
        project = _scoped_project(conn, id, user)
        docs = payload.get("docs")
        if not isinstance(docs, list):
            files = _files_for_debt(conn, id)
            docs = [f for f in files
                    if f["path"].endswith((".md", ".rst", ".txt"))]
        symbols = payload.get("symbols") or payload.get("code_symbols") or []
        if not symbols:
            files = _files_for_debt(conn, id)
            syms: set[str] = set()
            import ast as _ast
            for f in files:
                if not f["path"].endswith(".py"):
                    continue
                try:
                    tree = _ast.parse(f["content"] or "")
                except (SyntaxError, ValueError):
                    continue
                for node in _ast.walk(tree):
                    if isinstance(node, (_ast.FunctionDef,
                                         _ast.AsyncFunctionDef,
                                         _ast.ClassDef)):
                        syms.add(node.name)
            symbols = sorted(syms)
        out = _debt.doc_drift(
            [d for d in docs if isinstance(d, dict)], [str(s) for s in symbols])
        _audit(conn, str(project["org_id"]), str(user["id"]), "doc.drift",
               "project", id, {"count": out["count"]})
    return {"project_id": id, **out}


@router.post("/{id}/change-intel")
def post_change_intel(id: str, payload: dict = Body(default_factory=dict),
                      user: dict = Depends(get_current_user)):
    with dbmod.get_db() as conn:
        _ensure_all(conn)
        project = _scoped_project(conn, id, user)
        files = payload.get("files") or payload.get("files_changed")
        out = _debt.change_intel(
            dict(payload.get("diff") or payload.get("diff_summary") or payload),
            [str(f) for f in files] if isinstance(files, list) else None)
        _audit(conn, str(project["org_id"]), str(user["id"]), "change.intel",
               "project", id, {"risk": out["risk"]})
    return {"project_id": id, **out}


# ---------------------------------------------------------------------------
# quality
# ---------------------------------------------------------------------------

@router.get("/{id}/quality/{agent}")
def get_quality(id: str, agent: str,
                user: dict = Depends(get_current_user)):
    with dbmod.get_db() as conn:
        _ensure_all(conn)
        project = _scoped_project(conn, id, user)
        q = _quality.compute_quality(conn, agent, id)
        row = _quality.store(conn, str(project["org_id"]), agent, q)
        return {"project_id": id, "agent": agent, "quality": q,
                "score_id": row["id"]}


@router.post("/{id}/quality/{agent}/regressions",
             status_code=status.HTTP_201_CREATED)
def save_regression(id: str, agent: str,
                    payload: dict = Body(default_factory=dict),
                    user: dict = Depends(get_current_user)):
    with dbmod.get_db() as conn:
        _ensure_all(conn)
        project = _scoped_project(conn, id, user)
        try:
            row = _quality.save_regression(
                conn, str(project["org_id"]), agent,
                str(payload.get("prompt") or ""),
                str(payload.get("model") or ""),
                str(payload.get("task") or ""),
                str(payload.get("expected") or ""),
                str(payload.get("actual") or ""),
                float(payload.get("score", 0)))
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail={
                "code": "bad_regression", "message": str(exc)}) from exc
        _audit(conn, str(project["org_id"]), str(user["id"]),
               "quality.regression", "quality_regression", row["id"],
               {"project_id": id, "agent": agent})
    return row


# ---------------------------------------------------------------------------
# postmortems
# ---------------------------------------------------------------------------

def _render_postmortem(incident: dict[str, Any],
                       events: list[dict[str, Any]],
                       extra: dict[str, Any]) -> str:
    g = lambda k, d="": str(extra.get(k) or incident.get(k) or d)
    lines = [f"# Postmortem — {incident.get('title') or 'Untitled'}", "",
             f"Incident: `{incident.get('id')}` · Severity: "
             f"**{incident.get('severity')}** · Status: {incident.get('status')}"]
    sections: dict[str, str] = {
        "Summary": g("summary", f"{incident.get('title')} "
                                f"({incident.get('severity')} severity)."),
        "Timeline": "\n".join(
            f"- {e.get('created_at')}: [{e.get('kind')}] {e.get('message')}"
            for e in events) or "_No events recorded._",
        "Impact": g("impact", "Impact under assessment."),
        "Root Cause": g("root_cause", incident.get("diagnosis")
                        or "Root cause under investigation."),
        "Contributing Factors": g("contributing_factors",
                                  "To be determined from review."),
        "Detection": g("detection", "Detected via monitoring / report."),
        "Response": g("response", "Responder triaged per runbook."),
        "Resolution": g("resolution", incident.get("resolution")
                        or "Resolution pending."),
        "Action Items": g("action_items", "- [ ] Add regression guard\n"
                                          "- [ ] Review alerting threshold"),
        "Lessons Learned": g("lessons_learned",
                             "Document what went well and what to improve."),
    }
    for title in _POSTMORTEM_SECTIONS:
        lines += ["", f"## {title}", "", sections[title]]
    lines += [""]
    return "\n".join(lines)


@router.post("/{id}/incidents/{iid}/postmortem",
             status_code=status.HTTP_201_CREATED)
def create_postmortem(id: str, iid: str,
                      payload: dict = Body(default_factory=dict),
                      user: dict = Depends(get_current_user)):
    with dbmod.get_db() as conn:
        _ensure_all(conn)
        project = _scoped_project(conn, id, user)
        org_id = str(project["org_id"])
        row = conn.execute("SELECT * FROM incidents WHERE id = ?"
                           " AND project_id = ?", (iid, id)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail={
                "code": "not_found", "message": "Incident not found"})
        incident = dbmod.row_to_dict(row)
        try:
            events = [dbmod.row_to_dict(r) for r in conn.execute(
                "SELECT * FROM incident_events WHERE incident_id = ?"
                " ORDER BY created_at ASC", (iid,)).fetchall()]
        except sqlite3.Error:
            events = []
        doc = _render_postmortem(incident, events, dict(payload or {}))
        conn.execute("INSERT OR REPLACE INTO postmortems(incident_id, doc)"
                     " VALUES (?, ?)", (iid, doc))
        _audit(conn, org_id, str(user["id"]), "incident.postmortem",
               "incident", iid, {"project_id": id})
    eventbus.publish(org_id, "incident.postmortem",
                     {"project_id": id, "incident_id": iid})
    return {"project_id": id, "incident_id": iid, "doc": doc}


# ---------------------------------------------------------------------------
# quotas
# ---------------------------------------------------------------------------

@router.get("/{id}/quotas")
def list_quotas(id: str, user: dict = Depends(get_current_user)):
    with dbmod.get_db() as conn:
        _ensure_all(conn)
        project = _scoped_project(conn, id, user)
        rows = conn.execute(
            "SELECT * FROM quotas WHERE project_id = ? OR org_id = ?"
            " ORDER BY created_at ASC",
            (id, str(project["org_id"]))).fetchall()
        return {"project_id": id,
                "items": [dbmod.row_to_dict(r) for r in rows]}


@router.post("/{id}/quotas", status_code=status.HTTP_201_CREATED)
def create_quota(id: str, payload: dict = Body(default_factory=dict),
                 user: dict = Depends(get_current_user)):
    kind = str(payload.get("kind") or "llm").strip()[:60]
    try:
        limit = float(payload.get("limit_value",
                                  payload.get("limit", 0)))
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail={
            "code": "bad_quota", "message": f"invalid limit: {exc}"}) from exc
    with dbmod.get_db() as conn:
        _ensure_all(conn)
        project = _scoped_project(conn, id, user)
        org_id = str(project["org_id"])
        qid = dbmod.gen_id()
        now = dbmod.now_iso()
        conn.execute(
            "INSERT INTO quotas(id, org_id, project_id, scope, kind,"
            " limit_value, used_value, created_at, updated_at)"
            " VALUES (?, ?, ?, 'project', ?, ?, 0, ?, ?)",
            (qid, org_id, id, kind, limit, now, now))
        _audit(conn, org_id, str(user["id"]), "quota.create", "quota", qid,
               {"project_id": id, "kind": kind, "limit": limit})
    return {"id": qid, "project_id": id, "kind": kind, "limit_value": limit,
            "used_value": 0}


@router.post("/{id}/quotas/check")
def check_quota(id: str, payload: dict = Body(default_factory=dict),
                user: dict = Depends(get_current_user)):
    kind = str(payload.get("kind") or "llm").strip()
    try:
        amount = float(payload.get("amount", 1))
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail={
            "code": "bad_quota", "message": f"invalid amount: {exc}"}) from exc
    with dbmod.get_db() as conn:
        _ensure_all(conn)
        project = _scoped_project(conn, id, user)
        org_id = str(project["org_id"])
        row = conn.execute("SELECT * FROM quotas WHERE project_id = ?"
                           " AND kind = ? ORDER BY created_at DESC LIMIT 1",
                           (id, kind)).fetchone()
        if row is None:
            row = conn.execute("SELECT * FROM quotas WHERE org_id = ?"
                               " AND project_id = '' AND kind = ?"
                               " ORDER BY created_at DESC LIMIT 1",
                               (org_id, kind)).fetchone()
        if row is None:
            return {"project_id": id, "kind": kind, "allowed": True,
                    "reason": "no quota configured"}
        q = dbmod.row_to_dict(row)
        used = float(q.get("used_value") or 0)
        limit = float(q.get("limit_value") or 0)
        if used + amount > limit:
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail={"code": "quota_exceeded",
                        "message": f"Quota exceeded for {kind}:"
                                   f" used {used} + {amount} > limit {limit}"})
        conn.execute("UPDATE quotas SET used_value = ?, updated_at = ?"
                     " WHERE id = ?", (used + amount, dbmod.now_iso(),
                                       q["id"]))
        _audit(conn, org_id, str(user["id"]), "quota.check", "quota",
               q["id"], {"project_id": id, "kind": kind, "amount": amount})
    return {"project_id": id, "kind": kind, "allowed": True,
            "used": used + amount, "limit": limit}
