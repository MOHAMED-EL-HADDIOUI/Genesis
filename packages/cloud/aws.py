"""AWS provider: descriptor builders + fail-closed apply (C3).

Services: ECR / ECS / EKS / RDS / S3 / SecretsManager / CloudWatch / IAM / VPC.

Live calls are out of scope for v0.4: this module performs no network I/O
and imports no SDK. ``urllib``-based SigV4 signing is deliberately not
implemented here (documented gap, not a silent stub): :meth:`AwsProvider.apply`
raises :class:`UnavailableError` with zero mutations when credentials are
absent — which is always, on machines without ``AWS_ACCESS_KEY_ID`` /
``AWS_SECRET_ACCESS_KEY`` configured.
"""

from __future__ import annotations

import os
from typing import Any

from .base import (
    CloudProvider,
    ComputeFacet,
    ContainerFacet,
    DatabaseFacet,
    MonitoringFacet,
    NetworkFacet,
    SecretFacet,
    StorageFacet,
    UnavailableError,
    make_descriptor,
)

PROVIDER_NAME = "aws"
DEFAULT_REGION = "us-east-1"

CAPABILITIES: dict[str, list[str]] = {
    "ecr": ["plan", "apply", "destroy", "verify"],
    "ecs": ["plan", "apply", "destroy", "verify"],
    "eks": ["plan", "apply", "destroy", "verify"],
    "rds": ["plan", "apply", "destroy", "verify"],
    "s3": ["plan", "apply", "destroy", "verify"],
    "secretsmanager": ["plan", "apply", "destroy", "verify"],
    "cloudwatch": ["plan", "apply", "destroy"],
    "iam": ["plan", "apply", "destroy"],
    "vpc": ["plan", "apply", "destroy"],
}

_CRED_VARS = ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY")


def has_credentials(env: dict[str, str] | None = None) -> bool:
    """Return True only when both AWS credential env vars are non-empty."""
    src = env if env is not None else os.environ
    return all(str(src.get(var) or "").strip() for var in _CRED_VARS)


def credential_probe() -> dict[str, Any]:
    """Probe AWS credential presence. Never raises; honest offline result."""
    try:
        missing = [var for var in _CRED_VARS if not str(os.environ.get(var) or "").strip()]
        if missing:
            return {
                "provider": PROVIDER_NAME,
                "ok": False,
                "reason": f"no AWS credentials: missing {', '.join(missing)}",
                "checked": list(_CRED_VARS),
            }
        return {
            "provider": PROVIDER_NAME,
            "ok": True,
            "reason": "credential env vars present (not validated against STS)",
            "checked": list(_CRED_VARS),
        }
    except Exception as exc:  # never raise out of a probe
        return {"provider": PROVIDER_NAME, "ok": False,
                "reason": f"probe failed: {exc}", "checked": list(_CRED_VARS)}


def _ctx(ctx: dict[str, Any] | None) -> dict[str, Any]:
    ctx = dict(ctx or {})
    ctx.setdefault("region", DEFAULT_REGION)
    return ctx


def _ids(ctx: dict[str, Any]) -> tuple[str, str, str]:
    return (str(ctx.get("project_id") or ""), str(ctx.get("deployment_id") or ""),
            str(ctx.get("org_id") or ""))


# ---------------------------------------------------------------------------
# Descriptor builders (pure functions, used by facets + tests)
# ---------------------------------------------------------------------------

def build_vpc(ctx: dict[str, Any]) -> dict[str, Any]:
    """Build the VPC descriptor (private subnets, no 0.0.0.0/0 ingress)."""
    ctx = _ctx(ctx)
    project_id, deployment_id, org_id = _ids(ctx)
    return make_descriptor(
        provider=PROVIDER_NAME, service="vpc", kind="aws_vpc",
        name=f"genesis-{project_id or 'app'}-vpc",
        config={"region": ctx["region"], "cidr": "10.0.0.0/16",
                "private_subnets": ["10.0.1.0/24", "10.0.2.0/24"],
                "ingress": [{"port": 443, "cidr": "10.0.0.0/16"}]},
        project_id=project_id, deployment_id=deployment_id, org_id=org_id,
        estimated_monthly_usd=0.0,
    )


def build_ecr(ctx: dict[str, Any], service: str = "api") -> dict[str, Any]:
    """Build an ECR repository descriptor for ``service``."""
    ctx = _ctx(ctx)
    project_id, deployment_id, org_id = _ids(ctx)
    return make_descriptor(
        provider=PROVIDER_NAME, service="ecr", kind="aws_ecr_repository",
        name=f"genesis-{project_id or 'app'}-{service}",
        config={"region": ctx["region"], "image_scanning": True,
                "encryption": "AES256"},
        project_id=project_id, deployment_id=deployment_id, org_id=org_id,
        dependencies=[f"genesis-{project_id or 'app'}-vpc"],
        estimated_monthly_usd=5.0,
    )


def build_compute(ctx: dict[str, Any], service: str = "api",
                  flavor: str = "ecs") -> dict[str, Any]:
    """Build an ECS service (default) or EKS node-group descriptor."""
    ctx = _ctx(ctx)
    project_id, deployment_id, org_id = _ids(ctx)
    kind = "aws_ecs_service" if flavor != "eks" else "aws_eks_node_group"
    return make_descriptor(
        provider=PROVIDER_NAME, service=flavor, kind=kind,
        name=f"genesis-{project_id or 'app'}-{service}-{flavor}",
        config={"region": ctx["region"], "cpu": "1 vCPU", "memory": "2GiB",
                "desired_count": 2, "environment": ctx.get("environment", "staging")},
        project_id=project_id, deployment_id=deployment_id, org_id=org_id,
        dependencies=[f"genesis-{project_id or 'app'}-vpc",
                      f"genesis-{project_id or 'app'}-{service}"],
        estimated_monthly_usd=55.0,
    )


def build_database(ctx: dict[str, Any], engine: str = "postgres") -> dict[str, Any]:
    """Build a private, encrypted RDS descriptor."""
    ctx = _ctx(ctx)
    project_id, deployment_id, org_id = _ids(ctx)
    return make_descriptor(
        provider=PROVIDER_NAME, service="rds", kind="aws_db_instance",
        name=f"genesis-{project_id or 'app'}-db",
        config={"region": ctx["region"], "engine": engine or "postgres",
                "instance_class": "db.t4g.micro", "storage_gb": 20,
                "encrypted": True, "publicly_accessible": False,
                "multi_az": bool(ctx.get("environment") == "production")},
        project_id=project_id, deployment_id=deployment_id, org_id=org_id,
        dependencies=[f"genesis-{project_id or 'app'}-vpc"],
        estimated_monthly_usd=15.0,
    )


def build_storage(ctx: dict[str, Any]) -> dict[str, Any]:
    """Build an encrypted S3 bucket descriptor."""
    ctx = _ctx(ctx)
    project_id, deployment_id, org_id = _ids(ctx)
    return make_descriptor(
        provider=PROVIDER_NAME, service="s3", kind="aws_s3_bucket",
        name=f"genesis-{project_id or 'app'}-assets",
        config={"region": ctx["region"], "versioning": True,
                "encryption": "AES256", "public_access_block": True},
        project_id=project_id, deployment_id=deployment_id, org_id=org_id,
        estimated_monthly_usd=2.0,
    )


def build_secret(ctx: dict[str, Any]) -> dict[str, Any]:
    """Build a SecretsManager entry descriptor."""
    ctx = _ctx(ctx)
    project_id, deployment_id, org_id = _ids(ctx)
    return make_descriptor(
        provider=PROVIDER_NAME, service="secretsmanager",
        kind="aws_secretsmanager_secret",
        name=f"genesis-{project_id or 'app'}-secrets",
        config={"region": ctx["region"], "rotation_days": 90},
        project_id=project_id, deployment_id=deployment_id, org_id=org_id,
        estimated_monthly_usd=1.0,
    )


def build_monitoring(ctx: dict[str, Any]) -> dict[str, Any]:
    """Build a CloudWatch alarms/logs descriptor."""
    ctx = _ctx(ctx)
    project_id, deployment_id, org_id = _ids(ctx)
    return make_descriptor(
        provider=PROVIDER_NAME, service="cloudwatch", kind="aws_cloudwatch_alarms",
        name=f"genesis-{project_id or 'app'}-alarms",
        config={"region": ctx["region"], "metrics": ["cpu", "latency_p95", "error_rate"]},
        project_id=project_id, deployment_id=deployment_id, org_id=org_id,
        estimated_monthly_usd=3.0,
    )


def build_iam(ctx: dict[str, Any]) -> dict[str, Any]:
    """Build a least-privilege IAM role descriptor."""
    ctx = _ctx(ctx)
    project_id, deployment_id, org_id = _ids(ctx)
    return make_descriptor(
        provider=PROVIDER_NAME, service="iam", kind="aws_iam_role",
        name=f"genesis-{project_id or 'app'}-role",
        config={"region": ctx["region"], "policies": ["readonly-ecr", "write-logs"],
                "admin": False},
        project_id=project_id, deployment_id=deployment_id, org_id=org_id,
        estimated_monthly_usd=0.0,
    )


# ---------------------------------------------------------------------------
# Facets
# ---------------------------------------------------------------------------

class _Compute(ComputeFacet):
    def plan(self, config: dict[str, Any], ctx: dict[str, Any]) -> list[dict[str, Any]]:
        return [build_compute(ctx, str(config.get("service") or "api"),
                              str(config.get("flavor") or "ecs"))]


class _Database(DatabaseFacet):
    def plan(self, config: dict[str, Any], ctx: dict[str, Any]) -> list[dict[str, Any]]:
        return [build_database(ctx, str(config.get("engine") or "postgres"))]


class _Container(ContainerFacet):
    def plan(self, config: dict[str, Any], ctx: dict[str, Any]) -> list[dict[str, Any]]:
        return [build_ecr(ctx, str(config.get("service") or "api"))]


class _Storage(StorageFacet):
    def plan(self, config: dict[str, Any], ctx: dict[str, Any]) -> list[dict[str, Any]]:
        return [build_storage(ctx)]


class _Secret(SecretFacet):
    def plan(self, config: dict[str, Any], ctx: dict[str, Any]) -> list[dict[str, Any]]:
        return [build_secret(ctx)]


class _Network(NetworkFacet):
    def plan(self, config: dict[str, Any], ctx: dict[str, Any]) -> list[dict[str, Any]]:
        return [build_vpc(ctx)]


class _Monitoring(MonitoringFacet):
    def plan(self, config: dict[str, Any], ctx: dict[str, Any]) -> list[dict[str, Any]]:
        return [build_monitoring(ctx)]


# ---------------------------------------------------------------------------
# Provider
# ---------------------------------------------------------------------------

class AwsProvider(CloudProvider):
    """AWS provider: dry-run plan, fail-closed apply."""

    name = PROVIDER_NAME
    default_region = DEFAULT_REGION

    def __init__(self) -> None:
        self.compute = _Compute()
        self.database = _Database()
        self.container = _Container()
        self.storage = _Storage()
        self.secret = _Secret()
        self.network = _Network()
        self.monitoring = _Monitoring()

    def capabilities(self) -> dict[str, list[str]]:
        return {svc: list(acts) for svc, acts in CAPABILITIES.items()}

    def credential_probe(self) -> dict[str, Any]:
        return credential_probe()

    def plan(self, architecture: dict[str, Any],
             ctx: dict[str, Any]) -> list[dict[str, Any]]:
        arch = dict(architecture or {})
        ctx = _ctx(ctx)
        services = arch.get("services") or ["api"]
        if isinstance(services, str):
            services = [services]
        out: list[dict[str, Any]] = [build_vpc(ctx), build_iam(ctx)]
        for svc in sorted(set(str(s) for s in services)):
            out.append(build_ecr(ctx, svc))
            out.append(build_compute(ctx, svc, str(arch.get("compute") or "ecs")))
        out.append(build_database(ctx, str(arch.get("db") or "postgres")))
        out.append(build_storage(ctx))
        out.append(build_secret(ctx))
        out.append(build_monitoring(ctx))
        return out

    def apply(self, descriptors: list[dict[str, Any]],
              ctx: dict[str, Any]) -> dict[str, Any]:
        probe = credential_probe()
        if not probe.get("ok"):
            raise UnavailableError(
                f"SKIPPED: AWS apply unavailable — {probe.get('reason')}",
                details={"code": "no_credentials", "provider": PROVIDER_NAME,
                         "checked": probe.get("checked", [])},
            )
        # Credentials present but SigV4 live calls are out of scope: still
        # refuse rather than perform unsigned mutations.
        raise UnavailableError(
            "SKIPPED: AWS live apply not implemented (SigV4 signing out of scope)",
            details={"code": "no_credentials", "provider": PROVIDER_NAME},
        )

    def destroy(self, descriptors: list[dict[str, Any]],
                ctx: dict[str, Any]) -> list[dict[str, Any]]:
        return self.destroy_plan(descriptors)


__all__ = [
    "PROVIDER_NAME", "DEFAULT_REGION", "CAPABILITIES",
    "AwsProvider", "has_credentials", "credential_probe",
    "build_vpc", "build_ecr", "build_compute", "build_database",
    "build_storage", "build_secret", "build_monitoring", "build_iam",
]
