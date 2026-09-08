"""Cloud providers + infra plan + terraform + cost router (v0.4 C3, additive).

- ``GET /api/v1/cloud/providers`` — capabilities + honest credential probes.
- ``POST /api/v1/projects/{id}/cloud/plan`` — build plan, write
  ``INFRASTRUCTURE_PLAN.md`` into the generated dir, audit.
- ``POST /api/v1/projects/{id}/cloud/estimate`` — cost breakdown + guard
  verdict (over caps → 402).
- ``POST /api/v1/projects/{id}/cloud/terraform`` — files dict + offline
  validation (+ live fmt/validate when the binary exists, else SKIP).
- ``POST /api/v1/projects/{id}/cloud/apply`` — 409 SKIPPED
  ``{code: no_credentials}`` without creds; never fake-applies.
- ``POST /api/v1/projects/{id}/cloud/destroy`` — same gate (destroy plan).

Tenant-scoped through the parent project row; mutations write audit rows.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, status

from genesis_api import db as dbmod
from genesis_api import events as eventbus
from genesis_api.security import assert_org_access, get_current_user

# Make `<root>/packages/*` importable as `packages.*` (namespace import via
# the repo root — never the packages dir itself, which would shadow stdlib
# module names such as `secrets`).
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent
if _REPO_ROOT.is_dir() and str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

try:  # canonical layout: `packages.cloud.*`
    from packages.cloud.aws import AwsProvider
    from packages.cloud.azure import AzureProvider
    from packages.cloud.base import UnavailableError
    from packages.cloud.cost import BudgetGuard, CostEstimator, CostMonitor
    from packages.cloud.gcp import GcpProvider
    from packages.cloud.plan import SUPPORTED_PROVIDERS, build_plan, plan_hash
    from packages.cloud.terraform import (
        generate as tf_generate,
    )
    from packages.cloud.terraform import (
        policy_validate as tf_policy_validate,
    )
    from packages.cloud.terraform import (
        run_terraform as tf_run,
    )
    from packages.cloud.terraform import (
        validate_hcl as tf_validate_hcl,
    )
except ImportError:  # fallback: `packages/` directly on sys.path
    from cloud.aws import AwsProvider  # type: ignore[no-redef]
    from cloud.azure import AzureProvider  # type: ignore[no-redef]
    from cloud.base import UnavailableError  # type: ignore[no-redef]
    from cloud.cost import BudgetGuard, CostEstimator, CostMonitor  # type: ignore[no-redef]
    from cloud.gcp import GcpProvider  # type: ignore[no-redef]
    from cloud.plan import SUPPORTED_PROVIDERS, build_plan, plan_hash  # type: ignore[no-redef]
    from cloud.terraform import generate as tf_generate  # type: ignore[no-redef]
    from cloud.terraform import policy_validate as tf_policy_validate  # type: ignore[no-redef]
    from cloud.terraform import run_terraform as tf_run  # type: ignore[no-redef]
    from cloud.terraform import validate_hcl as tf_validate_hcl  # type: ignore[no-redef]

router = APIRouter(tags=["cloud"])

_PROVIDERS = {"aws": AwsProvider, "azure": AzureProvider, "gcp": GcpProvider}


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _get_provider(name: str):
    lname = str(name or "aws").lower()
    cls = _PROVIDERS.get(lname)
    if cls is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "bad_provider",
                    "message": f"provider must be one of {sorted(_PROVIDERS)}"},
        )
    return cls()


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


def _audit(conn, org_id: str, actor_id: str, action: str,
           entity_id: str, meta: dict[str, Any] | None = None) -> None:
    conn.execute(
        "INSERT INTO audit_logs(id, org_id, actor_id, action, entity, entity_id,"
        " meta_json, request_id, created_at) VALUES (?, ?, ?, ?, 'project', ?, ?, '', ?)",
        (dbmod.gen_id(), org_id, actor_id, action, entity_id,
         json.dumps(meta or {}, separators=(",", ":"), default=str),
         dbmod.now_iso()),
    )


def _generated_dir(project_id: str) -> Path:
    here = Path.cwd()
    candidates = [
        here / "generated_projects" / project_id,
        here.parent / "generated_projects" / project_id,
        Path(__file__).resolve().parents[4] / "generated_projects" / project_id,
    ]
    for cand in candidates:
        if cand.is_dir():
            return cand
    target = candidates[2]
    target.mkdir(parents=True, exist_ok=True)
    return target


def _ctx_for(project: dict[str, Any], deployment_id: str = "",
             region: str = "", environment: str = "staging") -> dict[str, Any]:
    return {"project_id": str(project.get("id") or ""),
            "deployment_id": str(deployment_id or ""),
            "org_id": str(project.get("org_id") or ""),
            "region": str(region or ""),
            "environment": str(environment or "staging")}


# ---------------------------------------------------------------------------
# endpoints
# ---------------------------------------------------------------------------

@router.get("/api/v1/cloud/providers")
def list_providers(user: dict = Depends(get_current_user)) -> dict[str, Any]:
    """Return per-provider capabilities + honest credential probe results."""
    _ = user
    providers: list[dict[str, Any]] = []
    for name in sorted(_PROVIDERS):
        inst = _get_provider(name)
        try:
            probe = inst.credential_probe()
        except Exception as exc:  # probes must never raise
            probe = {"provider": name, "ok": False,
                     "reason": f"probe failed: {exc}", "checked": []}
        providers.append({"name": name,
                          "capabilities": inst.capabilities(),
                          "credential": probe})
    return {"providers": providers}


@router.post("/api/v1/projects/{id}/cloud/plan")
def cloud_plan(
    id: str,
    payload: dict = Body(default_factory=dict),
    user: dict = Depends(get_current_user),
) -> dict[str, Any]:
    """Build the infra plan, persist INFRASTRUCTURE_PLAN.md, audit."""
    arch = payload.get("arch") or payload.get("architecture") or {}
    provider = str(payload.get("provider") or "aws").lower()
    environment = str(payload.get("environment") or "staging")
    if provider not in SUPPORTED_PROVIDERS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "bad_provider",
                    "message": f"provider must be one of {list(SUPPORTED_PROVIDERS)}"},
        )
    with dbmod.get_db() as conn:
        project = _scoped_project(conn, id, user)
        org_id = str(project["org_id"])
        built = build_plan(dict(arch) if isinstance(arch, dict) else {},
                           provider=provider, project_id=id,
                           deployment_id=str(payload.get("deployment_id") or ""),
                           org_id=org_id, environment=environment)
        try:
            dest = _generated_dir(id) / "INFRASTRUCTURE_PLAN.md"
            dest.write_text(built["markdown"], encoding="utf-8")
            plan_path = str(dest)
        except OSError as exc:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail={"code": "plan_write_failed",
                        "message": f"could not write INFRASTRUCTURE_PLAN.md: {exc}"},
            ) from exc
        _audit(conn, org_id, str(user["id"]), "cloud.plan", id,
               {"provider": provider, "environment": environment,
                "resources": built["plan"]["resource_count"],
                "hash": plan_hash(built["markdown"])})
    eventbus.publish(org_id, "cloud.plan_created",
                     {"project_id": id, "provider": provider})
    return {"project_id": id, "provider": provider, "path": plan_path,
            "hash": plan_hash(built["markdown"]), "plan": built["plan"],
            "markdown": built["markdown"]}


@router.post("/api/v1/projects/{id}/cloud/estimate")
def cloud_estimate(
    id: str,
    payload: dict = Body(default_factory=dict),
    user: dict = Depends(get_current_user),
) -> dict[str, Any]:
    """Cost breakdown + BudgetGuard verdict (over caps → 402)."""
    arch = payload.get("arch") or payload.get("architecture") or {}
    provider = str(payload.get("provider") or "aws").lower()
    guard_spec = payload.get("guard") or {}
    if provider not in SUPPORTED_PROVIDERS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "bad_provider",
                    "message": f"provider must be one of {list(SUPPORTED_PROVIDERS)}"},
        )
    with dbmod.get_db() as conn:
        project = _scoped_project(conn, id, user)
        org_id = str(project["org_id"])
        built = build_plan(dict(arch) if isinstance(arch, dict) else {},
                           provider=provider, project_id=id,
                           deployment_id=str(payload.get("deployment_id") or ""),
                           org_id=org_id,
                           environment=str(payload.get("environment") or "staging"))
        estimate = CostEstimator().estimate(built["plan"]["resources"])
        guard = BudgetGuard.from_spec(dict(guard_spec) if isinstance(guard_spec, dict) else {})
        verdict = guard.verdict(estimate["total_monthly_usd"])
        # Track into quotas (kind=cloud:*) — best effort, never fails the call.
        try:
            CostMonitor().track(conn, org_id, id, {
                "compute": estimate["total_monthly_usd"], "db": 0.0, "storage": 0.0,
                "network": 0.0, "llm": 0.0, "ci": 0.0, "observability": 0.0})
        except Exception:
            pass
        _audit(conn, org_id, str(user["id"]), "cloud.estimate", id,
               {"provider": provider, "total": estimate["total_monthly_usd"],
                "blocked": verdict["blocked"]})
        if verdict["blocked"]:
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail={"code": "budget_exceeded",
                        "message": "; ".join(verdict["reasons"]),
                        "estimate": estimate, "verdict": verdict},
            )
    eventbus.publish(org_id, "cloud.estimated",
                     {"project_id": id, "total": estimate["total_monthly_usd"]})
    return {"project_id": id, "provider": provider, "estimate": estimate,
            "verdict": verdict}


@router.post("/api/v1/projects/{id}/cloud/terraform")
def cloud_terraform(
    id: str,
    payload: dict = Body(default_factory=dict),
    user: dict = Depends(get_current_user),
) -> dict[str, Any]:
    """Generate terraform files + offline validation (+ live runs if present)."""
    arch = payload.get("arch") or payload.get("architecture") or {}
    provider = str(payload.get("provider") or "aws").lower()
    environment = str(payload.get("environment") or "staging")
    if provider not in SUPPORTED_PROVIDERS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "bad_provider",
                    "message": f"provider must be one of {list(SUPPORTED_PROVIDERS)}"},
        )
    with dbmod.get_db() as conn:
        project = _scoped_project(conn, id, user)
        org_id = str(project["org_id"])
        built = build_plan(dict(arch) if isinstance(arch, dict) else {},
                           provider=provider, project_id=id,
                           deployment_id=str(payload.get("deployment_id") or ""),
                           org_id=org_id, environment=environment)
        gen = tf_generate(provider, built["plan"]["resources"],
                          environment=environment,
                          region=(built["plan"]["regions"] or [""])[0])
        offline = tf_validate_hcl(gen["files"])
        live = tf_run(gen["files"])
        policy = tf_policy_validate(built["plan"]["resources"])
        _audit(conn, org_id, str(user["id"]), "cloud.terraform", id,
               {"provider": provider, "files": len(gen["files"]),
                "offline_ok": offline["ok"], "policy_ok": policy["ok"]})
    eventbus.publish(org_id, "cloud.terraform_generated",
                     {"project_id": id, "provider": provider})
    return {"project_id": id, "provider": provider, "files": gen["files"],
            "modules": gen["modules"], "offline_validation": offline,
            "live": live, "policy": policy}


@router.post("/api/v1/projects/{id}/cloud/apply")
def cloud_apply(
    id: str,
    payload: dict = Body(default_factory=dict),
    user: dict = Depends(get_current_user),
) -> dict[str, Any]:
    """Live apply gate — 409 SKIPPED {code: no_credentials} without creds."""
    provider = str(payload.get("provider") or "aws").lower()
    arch = payload.get("arch") or payload.get("architecture") or {}
    if provider not in SUPPORTED_PROVIDERS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "bad_provider",
                    "message": f"provider must be one of {list(SUPPORTED_PROVIDERS)}"},
        )
    with dbmod.get_db() as conn:
        project = _scoped_project(conn, id, user)
        org_id = str(project["org_id"])
        inst = _get_provider(provider)
        ctx = _ctx_for(project, str(payload.get("deployment_id") or ""),
                       str(payload.get("region") or ""),
                       str(payload.get("environment") or "staging"))
        descriptors = inst.plan(dict(arch) if isinstance(arch, dict) else {}, ctx)
        try:
            result = inst.apply(descriptors, ctx)
        except UnavailableError as exc:
            code = str(getattr(exc, "code", "no_credentials") or "no_credentials")
            details = dict(getattr(exc, "details", {}) or {})
            code = str(details.get("code") or code)
            _audit(conn, org_id, str(user["id"]), "cloud.apply_skipped", id,
                   {"provider": provider, "code": code,
                    "reason": str(exc)})
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": code, "message": f"SKIPPED: {exc}"},
            ) from exc
        _audit(conn, org_id, str(user["id"]), "cloud.apply", id,
               {"provider": provider})
    eventbus.publish(org_id, "cloud.applied", {"project_id": id, "provider": provider})
    return {"project_id": id, "provider": provider, "status": "applied",
            "result": result}


@router.post("/api/v1/projects/{id}/cloud/destroy")
def cloud_destroy(
    id: str,
    payload: dict = Body(default_factory=dict),
    user: dict = Depends(get_current_user),
) -> dict[str, Any]:
    """Destroy gate — same fail-closed 409 without creds; else destroy plan."""
    provider = str(payload.get("provider") or "aws").lower()
    arch = payload.get("arch") or payload.get("architecture") or {}
    if provider not in SUPPORTED_PROVIDERS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "bad_provider",
                    "message": f"provider must be one of {list(SUPPORTED_PROVIDERS)}"},
        )
    with dbmod.get_db() as conn:
        project = _scoped_project(conn, id, user)
        org_id = str(project["org_id"])
        inst = _get_provider(provider)
        ctx = _ctx_for(project, str(payload.get("deployment_id") or ""),
                       str(payload.get("region") or ""),
                       str(payload.get("environment") or "staging"))
        # Fail closed first: probe creds before returning any plan.
        try:
            probe = inst.credential_probe()
        except Exception as exc:  # probes must never raise
            probe = {"ok": False, "reason": f"probe failed: {exc}"}
        if not probe.get("ok"):
            _audit(conn, org_id, str(user["id"]), "cloud.destroy_skipped", id,
                   {"provider": provider, "code": "no_credentials",
                    "reason": str(probe.get("reason"))})
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "no_credentials",
                        "message": f"SKIPPED: destroy unavailable — {probe.get('reason')}"},
            )
        descriptors = inst.plan(dict(arch) if isinstance(arch, dict) else {}, ctx)
        plan = inst.destroy(descriptors, ctx)
        _audit(conn, org_id, str(user["id"]), "cloud.destroy_plan", id,
               {"provider": provider, "resources": len(plan)})
    eventbus.publish(org_id, "cloud.destroy_planned",
                     {"project_id": id, "provider": provider})
    return {"project_id": id, "provider": provider, "status": "destroy_planned",
            "plan": plan}


__all__ = ["router"]
