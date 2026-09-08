"""Trust endpoints: matrix, privileged-action gate, injection scan, LLM health.

All endpoints require auth. ``/org/llm-health`` is tenant-scoped through
the caller's org; ``/trust/check`` additionally verifies project
membership when a ``project_id`` is supplied (cross-tenant → 403).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status

from genesis_api import db as dbmod
from genesis_api.security import assert_org_access, get_current_user, resolve_org_id

try:  # repo-root layout (pytest)
    from packages.llm import health as _healthmod
    from packages.trust import injection as _injection
    from packages.trust import model as _trustmod
except ImportError:  # server layout (packages/ dir on sys.path)
    from llm import health as _healthmod  # type: ignore[no-redef]
    from trust import injection as _injection  # type: ignore[no-redef]
    from trust import model as _trustmod  # type: ignore[no-redef]

router = APIRouter(prefix="/api/v1", tags=["trust"])

#: Process-level health ledger backing ``GET /org/llm-health``.
LEDGER = _healthmod.HealthLedger()


def _audit_best_effort(conn, org_id: str, actor: str, action: str,
                       entity_id: str, meta: dict[str, Any]) -> None:
    try:
        import json as _json

        conn.execute(
            "INSERT INTO audit_logs(id, org_id, actor_id, action, entity, entity_id,"
            " meta_json, request_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, '', ?)",
            (dbmod.gen_id(), org_id, actor, action, "trust", entity_id,
             _json.dumps(meta, separators=(",", ":"), default=str), dbmod.now_iso()),
        )
        conn.commit()
    except Exception:
        pass


@router.get("/trust/matrix")
def get_matrix(user: dict = Depends(get_current_user)):
    """Return the agent trust matrix (risk, tools, models, envs, networks)."""
    return {"items": _trustmod.TRUST_MATRIX,
            "privileged_actions": _trustmod.PRIVILEGED_ACTIONS}


@router.post("/trust/check")
def check_gate(payload: dict = Body(default_factory=dict),
               user: dict = Depends(get_current_user)):
    """Gate ``{agent, action, context}`` → ``{allowed, need_approval}``.

    When ``context.project_id`` is supplied the caller's org membership is
    enforced against the project row (cross-tenant → 403).
    """
    agent = str(payload.get("agent") or "").strip()
    action = str(payload.get("action") or "").strip()
    context = payload.get("context") or {}
    if not agent:
        raise HTTPException(status_code=422, detail={"code": "agent_required",
                                                     "message": "agent is required"})
    if not action:
        raise HTTPException(status_code=422, detail={"code": "action_required",
                                                     "message": "action is required"})
    if not isinstance(context, dict):
        raise HTTPException(status_code=422, detail={"code": "context_invalid",
                                                     "message": "context must be an object"})
    with dbmod.get_db() as conn:
        org_id = ""
        project_id = str(context.get("project_id") or "")
        if project_id:
            row = conn.execute("SELECT org_id FROM projects WHERE id = ?",
                               (project_id,)).fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail={
                    "code": "not_found", "message": "Project not found"})
            try:
                pid = row["org_id"]
            except (TypeError, KeyError, IndexError):
                pid = row[0]
            org_id = assert_org_access(user, str(pid))
        else:
            try:
                org_id = resolve_org_id(user, payload.get("org_id"))
            except HTTPException:
                org_id = str(user.get("org_id") or "")
        verdict = _trustmod.check(action, agent, context, conn, org_id)
        _audit_best_effort(conn, org_id, str(user.get("id") or "unknown"),
                           "trust.check", agent,
                           {"action": action, "allowed": verdict["allowed"],
                            "need_approval": verdict["need_approval"]})
    return verdict


@router.post("/trust/scan")
def scan_text(payload: dict = Body(default_factory=dict),
              user: dict = Depends(get_current_user)):
    """Scan ``{text, source}`` for prompt-injection signals."""
    text = payload.get("text")
    source = str(payload.get("source") or "web")
    if not isinstance(text, str) or not text:
        raise HTTPException(status_code=422, detail={"code": "text_required",
                                                     "message": "text is required"})
    if source.lower() not in _injection.SOURCES:
        raise HTTPException(status_code=422, detail={
            "code": "source_invalid",
            "message": f"source must be one of {sorted(_injection.SOURCES)}"})
    verdict = _injection.PromptInjectionDetector.scan(text, source)
    verdict["trust_level"] = _injection.ContextTrustClassifier.level(source)
    return verdict


@router.get("/org/llm-health")
def llm_health(org_id: str | None = Query(default=None),
               user: dict = Depends(get_current_user)):
    """Return per-model health aggregates for the caller's org."""
    scope = resolve_org_id(user, org_id)
    try:
        with dbmod.get_db() as conn:
            LEDGER.load_history(conn, "llm_usage")
    except Exception:
        pass
    return {"org_id": scope, "models": LEDGER.aggregates()}
