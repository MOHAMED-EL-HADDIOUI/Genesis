"""Infrastructure plan engine: ARCH → INFRASTRUCTURE_PLAN.md + structured dict (C3).

Deterministic: services/regions are sorted, templates are fixed-order, so the
same input always renders byte-identical markdown (tests hash it).
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

SUPPORTED_PROVIDERS = ("aws", "azure", "gcp")

_PROVIDER_DEFAULT_REGION = {"aws": "us-east-1", "azure": "eastus", "gcp": "us-central1"}


def _norm_arch(architecture: dict[str, Any] | None) -> dict[str, Any]:
    arch = dict(architecture or {})
    services = arch.get("services") or ["api"]
    if isinstance(services, str):
        services = [services]
    services = sorted({str(s).strip() for s in services if str(s).strip()} or ["api"])
    regions = arch.get("regions") or [arch.get("region") or "default"]
    if isinstance(regions, str):
        regions = [regions]
    regions = sorted({str(r).strip() for r in regions if str(r).strip()} or ["default"])
    return {
        "services": services,
        "db": str(arch.get("db") or "postgres"),
        "regions": regions,
        "compute": str(arch.get("compute") or "managed"),
        "environment": str(arch.get("environment") or "staging"),
    }


def _provider_for(name: str) -> Any:
    lname = str(name or "aws").lower()
    if lname == "aws":
        from .aws import AwsProvider
        return AwsProvider()
    if lname == "azure":
        from .azure import AzureProvider
        return AzureProvider()
    if lname == "gcp":
        from .gcp import GcpProvider
        return GcpProvider()
    from .aws import AwsProvider
    return AwsProvider()


def build_plan(
    architecture: dict[str, Any] | None,
    *,
    provider: str = "aws",
    project_id: str = "",
    deployment_id: str = "",
    org_id: str = "",
    environment: str = "staging",
) -> dict[str, Any]:
    """Build ``{markdown, plan}`` for ``architecture`` on ``provider``.

    ``architecture`` accepts ``{services, db, regions, compute, environment}``.
    Pure + deterministic: no I/O, no clock, no randomness.
    """
    pname = str(provider or "aws").lower()
    if pname not in SUPPORTED_PROVIDERS:
        pname = "aws"
    arch = _norm_arch(architecture)
    arch["environment"] = str(environment or arch.get("environment") or "staging")
    region_default = _PROVIDER_DEFAULT_REGION[pname]
    regions = [r if r != "default" else region_default for r in arch["regions"]]

    ctx = {"project_id": str(project_id or ""), "deployment_id": str(deployment_id or ""),
           "org_id": str(org_id or ""), "region": regions[0],
           "environment": arch["environment"]}
    prov = _provider_for(pname)
    descriptors = prov.plan(arch, ctx)
    # Deterministic order: sort by (service, name).
    descriptors = sorted(descriptors,
                         key=lambda d: (str(d.get("service")), str(d.get("name"))))

    cost_total = round(sum(float(d.get("estimated_monthly_usd") or 0.0)
                           for d in descriptors), 2)
    edges = sorted({(dep, str(d.get("name")))
                    for d in descriptors for dep in (d.get("dependencies") or [])})

    plan: dict[str, Any] = {
        "provider": pname,
        "project_id": ctx["project_id"],
        "deployment_id": ctx["deployment_id"],
        "org_id": ctx["org_id"],
        "environment": arch["environment"],
        "services": arch["services"],
        "db": arch["db"],
        "regions": regions,
        "resources": descriptors,
        "resource_count": len(descriptors),
        "dependencies": [{"from": a, "to": b} for a, b in edges],
        "networking": {
            "vpc_cidr": "10.0.0.0/16",
            "subnets": "private-only",
            "ingress": "443 from VPC CIDR only (no 0.0.0.0/0)",
        },
        "iam": {"model": "least-privilege service role/identity",
                "admin": False, "rotation_days": 90},
        "estimated_monthly_usd": cost_total,
        "estimates": True,
        "security_risks": [
            "secret rotation depends on managed rotation schedule (90d)",
            "container image CVEs depend on registry scanning signal",
            "single-region deploy unless multiple regions requested",
        ],
        "failure_risks": [
            "AZ failure: multi-AZ only enabled for production database",
            "region outage: no cross-region failover in single-region plan",
            "traffic spike: fixed replica count, no autoscaling policy yet",
        ],
        "rollback": [
            "terraform destroy in reverse dependency order",
            "container registry images retained for re-deploy",
            "database snapshot before destroy (manual confirm)",
        ],
    }
    markdown = _render(plan)
    return {"markdown": markdown, "plan": plan}


def _render(plan: dict[str, Any]) -> str:
    """Render the canonical INFRASTRUCTURE_PLAN.md text (fixed template)."""
    lines: list[str] = [
        "# INFRASTRUCTURE_PLAN",
        "",
        f"provider: {plan['provider']}",
        f"environment: {plan['environment']}",
        f"project: {plan['project_id'] or 'unknown'}",
        f"deployment: {plan['deployment_id'] or 'none'}",
        f"org: {plan['org_id'] or 'unknown'}",
        "",
        "## services",
        "",
    ]
    for svc in plan["services"]:
        lines.append(f"- {svc}")
    lines += ["", "## regions", ""]
    for region in plan["regions"]:
        lines.append(f"- {region}")
    lines += ["", f"## resources ({plan['resource_count']})", ""]
    for desc in plan["resources"]:
        lines.append(
            f"- {desc.get('service')}/{desc.get('kind')} :: {desc.get('name')} "
            f"(~${float(desc.get('estimated_monthly_usd') or 0.0):.2f}/mo)"
        )
    lines += ["", "## dependencies", ""]
    if plan["dependencies"]:
        for edge in plan["dependencies"]:
            lines.append(f"- {edge['from']} -> {edge['to']}")
    else:
        lines.append("- none")
    lines += ["", "## networking", ""]
    for key in sorted(plan["networking"]):
        lines.append(f"- {key}: {plan['networking'][key]}")
    lines += ["", "## iam", ""]
    for key in sorted(plan["iam"]):
        lines.append(f"- {key}: {plan['iam'][key]}")
    lines += [
        "",
        "## cost",
        "",
        f"- estimated_monthly_usd: {plan['estimated_monthly_usd']:.2f}",
        "- estimates: documented rate-table estimates, not live pricing",
        "",
        "## security risks",
        "",
    ]
    for risk in plan["security_risks"]:
        lines.append(f"- {risk}")
    lines += ["", "## failure risks", ""]
    for risk in plan["failure_risks"]:
        lines.append(f"- {risk}")
    lines += ["", "## rollback", ""]
    for step in plan["rollback"]:
        lines.append(f"- {step}")
    lines.append("")
    return "\n".join(lines)


def plan_hash(markdown: str) -> str:
    """Return the sha256 hex of rendered markdown (determinism checks)."""
    return hashlib.sha256(str(markdown or "").encode("utf-8")).hexdigest()


def plan_fingerprint(architecture: dict[str, Any] | None, **kwargs: Any) -> str:
    """Hash the canonical JSON of inputs + rendered markdown."""
    built = build_plan(architecture, **kwargs)
    canon = json.dumps(built["plan"], sort_keys=True, separators=(",", ":"),
                       default=str)
    return hashlib.sha256((canon + "\n" + built["markdown"]).encode("utf-8")).hexdigest()


__all__ = ["SUPPORTED_PROVIDERS", "build_plan", "plan_hash", "plan_fingerprint"]
