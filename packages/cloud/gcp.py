"""GCP provider: descriptor builders + fail-closed apply (C3).

Services: ArtifactRegistry / CloudRun / GKE / CloudSQL / GCS / SecretManager /
Monitoring / IAM / VPC.

No Google SDK is imported. Live calls (OAuth2 + ``urllib`` Deployment Manager
/ Cloud API writes) are out of scope for v0.4: :meth:`GcpProvider.apply`
raises :class:`UnavailableError` with zero mutations when credentials are
absent.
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

PROVIDER_NAME = "gcp"
DEFAULT_REGION = "us-central1"

CAPABILITIES: dict[str, list[str]] = {
    "artifactregistry": ["plan", "apply", "destroy", "verify"],
    "cloudrun": ["plan", "apply", "destroy", "verify"],
    "gke": ["plan", "apply", "destroy", "verify"],
    "cloudsql": ["plan", "apply", "destroy", "verify"],
    "gcs": ["plan", "apply", "destroy", "verify"],
    "secretmanager": ["plan", "apply", "destroy", "verify"],
    "monitoring": ["plan", "apply", "destroy"],
    "iam": ["plan", "apply", "destroy"],
    "vpc": ["plan", "apply", "destroy"],
}

_CRED_VARS = ("GOOGLE_APPLICATION_CREDENTIALS", "GCP_PROJECT")


def has_credentials(env: dict[str, str] | None = None) -> bool:
    """Return True only when ADC path + project are both configured."""
    src = env if env is not None else os.environ
    return all(str(src.get(var) or "").strip() for var in _CRED_VARS)


def credential_probe() -> dict[str, Any]:
    """Probe GCP credential presence. Never raises; honest offline result."""
    try:
        missing = [var for var in _CRED_VARS if not str(os.environ.get(var) or "").strip()]
        if missing:
            return {
                "provider": PROVIDER_NAME,
                "ok": False,
                "reason": f"no GCP credentials: missing {', '.join(missing)}",
                "checked": list(_CRED_VARS),
            }
        adc = str(os.environ.get("GOOGLE_APPLICATION_CREDENTIALS") or "")
        if not os.path.exists(adc):
            return {
                "provider": PROVIDER_NAME,
                "ok": False,
                "reason": f"GOOGLE_APPLICATION_CREDENTIALS file not found: {adc}",
                "checked": list(_CRED_VARS),
            }
        return {
            "provider": PROVIDER_NAME,
            "ok": True,
            "reason": "ADC file present (not validated against Google tokeninfo)",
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


def build_vpc(ctx: dict[str, Any]) -> dict[str, Any]:
    """Build the VPC descriptor (private subnets, no open ingress)."""
    ctx = _ctx(ctx)
    project_id, deployment_id, org_id = _ids(ctx)
    return make_descriptor(
        provider=PROVIDER_NAME, service="vpc", kind="google_compute_network",
        name=f"genesis-{project_id or 'app'}-vpc",
        config={"region": ctx["region"], "auto_subnets": False,
                "subnets": ["10.2.1.0/24", "10.2.2.0/24"],
                "ingress": [{"port": 443, "cidr": "10.2.0.0/16"}]},
        project_id=project_id, deployment_id=deployment_id, org_id=org_id,
        estimated_monthly_usd=0.0,
    )


def build_registry(ctx: dict[str, Any], service: str = "api") -> dict[str, Any]:
    """Build an Artifact Registry descriptor for ``service``."""
    ctx = _ctx(ctx)
    project_id, deployment_id, org_id = _ids(ctx)
    return make_descriptor(
        provider=PROVIDER_NAME, service="artifactregistry",
        kind="google_artifact_registry_repository",
        name=f"genesis-{project_id or 'app'}-{service}",
        config={"region": ctx["region"], "format": "DOCKER",
                "vulnerability_scanning": True},
        project_id=project_id, deployment_id=deployment_id, org_id=org_id,
        dependencies=[f"genesis-{project_id or 'app'}-vpc"],
        estimated_monthly_usd=5.0,
    )


def build_compute(ctx: dict[str, Any], service: str = "api",
                  flavor: str = "cloudrun") -> dict[str, Any]:
    """Build a Cloud Run (default) or GKE descriptor."""
    ctx = _ctx(ctx)
    project_id, deployment_id, org_id = _ids(ctx)
    kind = "google_cloud_run_service" if flavor != "gke" else "google_container_cluster"
    svc_name = "cloudrun" if flavor != "gke" else "gke"
    return make_descriptor(
        provider=PROVIDER_NAME, service=svc_name, kind=kind,
        name=f"genesis-{project_id or 'app'}-{service}-{svc_name}",
        config={"region": ctx["region"], "cpu": "1", "memory": "2Gi",
                "min_instances": 1, "max_instances": 4,
                "environment": ctx.get("environment", "staging")},
        project_id=project_id, deployment_id=deployment_id, org_id=org_id,
        dependencies=[f"genesis-{project_id or 'app'}-vpc",
                      f"genesis-{project_id or 'app'}-{service}"],
        estimated_monthly_usd=45.0,
    )


def build_database(ctx: dict[str, Any], engine: str = "postgres") -> dict[str, Any]:
    """Build a private, encrypted Cloud SQL descriptor."""
    ctx = _ctx(ctx)
    project_id, deployment_id, org_id = _ids(ctx)
    return make_descriptor(
        provider=PROVIDER_NAME, service="cloudsql", kind="google_sql_database_instance",
        name=f"genesis-{project_id or 'app'}-db",
        config={"region": ctx["region"], "engine": engine or "postgres",
                "tier": "db-f1-micro", "disk_gb": 20,
                "encrypted": True, "private_network": True,
                "public_ip": False},
        project_id=project_id, deployment_id=deployment_id, org_id=org_id,
        dependencies=[f"genesis-{project_id or 'app'}-vpc"],
        estimated_monthly_usd=14.0,
    )


def build_storage(ctx: dict[str, Any]) -> dict[str, Any]:
    """Build an encrypted GCS bucket descriptor."""
    ctx = _ctx(ctx)
    project_id, deployment_id, org_id = _ids(ctx)
    return make_descriptor(
        provider=PROVIDER_NAME, service="gcs", kind="google_storage_bucket",
        name=f"genesis-{project_id or 'app'}-assets",
        config={"region": ctx["region"], "encrypted": True,
                "uniform_access": True, "public_access_prevention": "enforced"},
        project_id=project_id, deployment_id=deployment_id, org_id=org_id,
        estimated_monthly_usd=2.0,
    )


def build_secret(ctx: dict[str, Any]) -> dict[str, Any]:
    """Build a Secret Manager descriptor."""
    ctx = _ctx(ctx)
    project_id, deployment_id, org_id = _ids(ctx)
    return make_descriptor(
        provider=PROVIDER_NAME, service="secretmanager", kind="google_secret_manager_secret",
        name=f"genesis-{project_id or 'app'}-secrets",
        config={"region": ctx["region"], "rotation_days": 90},
        project_id=project_id, deployment_id=deployment_id, org_id=org_id,
        estimated_monthly_usd=1.0,
    )


def build_monitoring(ctx: dict[str, Any]) -> dict[str, Any]:
    """Build a Cloud Monitoring alerts descriptor."""
    ctx = _ctx(ctx)
    project_id, deployment_id, org_id = _ids(ctx)
    return make_descriptor(
        provider=PROVIDER_NAME, service="monitoring", kind="google_monitoring_alerts",
        name=f"genesis-{project_id or 'app'}-alerts",
        config={"region": ctx["region"], "metrics": ["cpu", "latency_p95", "error_rate"]},
        project_id=project_id, deployment_id=deployment_id, org_id=org_id,
        estimated_monthly_usd=3.0,
    )


def build_iam(ctx: dict[str, Any]) -> dict[str, Any]:
    """Build a least-privilege service-account descriptor."""
    ctx = _ctx(ctx)
    project_id, deployment_id, org_id = _ids(ctx)
    return make_descriptor(
        provider=PROVIDER_NAME, service="iam", kind="google_service_account",
        name=f"genesis-{project_id or 'app'}-sa",
        config={"region": ctx["region"],
                "roles": ["roles/artifactregistry.reader", "roles/monitoring.viewer"],
                "admin": False},
        project_id=project_id, deployment_id=deployment_id, org_id=org_id,
        estimated_monthly_usd=0.0,
    )


class _Compute(ComputeFacet):
    def plan(self, config: dict[str, Any], ctx: dict[str, Any]) -> list[dict[str, Any]]:
        return [build_compute(ctx, str(config.get("service") or "api"),
                              str(config.get("flavor") or "cloudrun"))]


class _Database(DatabaseFacet):
    def plan(self, config: dict[str, Any], ctx: dict[str, Any]) -> list[dict[str, Any]]:
        return [build_database(ctx, str(config.get("engine") or "postgres"))]


class _Container(ContainerFacet):
    def plan(self, config: dict[str, Any], ctx: dict[str, Any]) -> list[dict[str, Any]]:
        return [build_registry(ctx, str(config.get("service") or "api"))]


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


class GcpProvider(CloudProvider):
    """GCP provider: dry-run plan, fail-closed apply."""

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
            out.append(build_registry(ctx, svc))
            out.append(build_compute(ctx, svc, str(arch.get("compute") or "cloudrun")))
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
                f"SKIPPED: GCP apply unavailable — {probe.get('reason')}",
                details={"code": "no_credentials", "provider": PROVIDER_NAME,
                         "checked": probe.get("checked", [])},
            )
        raise UnavailableError(
            "SKIPPED: GCP live apply not implemented (cloud API writes out of scope)",
            details={"code": "no_credentials", "provider": PROVIDER_NAME},
        )

    def destroy(self, descriptors: list[dict[str, Any]],
                ctx: dict[str, Any]) -> list[dict[str, Any]]:
        return self.destroy_plan(descriptors)


__all__ = [
    "PROVIDER_NAME", "DEFAULT_REGION", "CAPABILITIES",
    "GcpProvider", "has_credentials", "credential_probe",
    "build_vpc", "build_registry", "build_compute", "build_database",
    "build_storage", "build_secret", "build_monitoring", "build_iam",
]
