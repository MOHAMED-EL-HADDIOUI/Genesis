"""Azure provider: descriptor builders + fail-closed apply (C3).

Services: ACR / ContainerApps / AKS / Postgres / Blob / KeyVault / Monitor /
Identity / VNet.

No Azure SDK is imported. Live ARM calls (Azure AD token + ``urllib`` PUT)
are out of scope for v0.4: :meth:`AzureProvider.apply` raises
:class:`UnavailableError` with zero mutations when credentials are absent.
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

PROVIDER_NAME = "azure"
DEFAULT_REGION = "eastus"

CAPABILITIES: dict[str, list[str]] = {
    "acr": ["plan", "apply", "destroy", "verify"],
    "containerapps": ["plan", "apply", "destroy", "verify"],
    "aks": ["plan", "apply", "destroy", "verify"],
    "postgres": ["plan", "apply", "destroy", "verify"],
    "blob": ["plan", "apply", "destroy", "verify"],
    "keyvault": ["plan", "apply", "destroy", "verify"],
    "monitor": ["plan", "apply", "destroy"],
    "identity": ["plan", "apply", "destroy"],
    "vnet": ["plan", "apply", "destroy"],
}

_CRED_VARS = ("AZURE_CLIENT_ID", "AZURE_CLIENT_SECRET", "AZURE_TENANT_ID")


def has_credentials(env: dict[str, str] | None = None) -> bool:
    """Return True only when all Azure service-principal vars are set."""
    src = env if env is not None else os.environ
    return all(str(src.get(var) or "").strip() for var in _CRED_VARS)


def credential_probe() -> dict[str, Any]:
    """Probe Azure credential presence. Never raises; honest offline result."""
    try:
        missing = [var for var in _CRED_VARS if not str(os.environ.get(var) or "").strip()]
        if missing:
            return {
                "provider": PROVIDER_NAME,
                "ok": False,
                "reason": f"no Azure credentials: missing {', '.join(missing)}",
                "checked": list(_CRED_VARS),
            }
        return {
            "provider": PROVIDER_NAME,
            "ok": True,
            "reason": "service-principal env vars present (not validated against AAD)",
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


def build_vnet(ctx: dict[str, Any]) -> dict[str, Any]:
    """Build the VNet descriptor (private subnets, no open ingress)."""
    ctx = _ctx(ctx)
    project_id, deployment_id, org_id = _ids(ctx)
    return make_descriptor(
        provider=PROVIDER_NAME, service="vnet", kind="azurerm_virtual_network",
        name=f"genesis-{project_id or 'app'}-vnet",
        config={"region": ctx["region"], "address_space": ["10.1.0.0/16"],
                "ingress": [{"port": 443, "cidr": "10.1.0.0/16"}]},
        project_id=project_id, deployment_id=deployment_id, org_id=org_id,
        estimated_monthly_usd=0.0,
    )


def build_acr(ctx: dict[str, Any], service: str = "api") -> dict[str, Any]:
    """Build an ACR registry descriptor for ``service``."""
    ctx = _ctx(ctx)
    project_id, deployment_id, org_id = _ids(ctx)
    return make_descriptor(
        provider=PROVIDER_NAME, service="acr", kind="azurerm_container_registry",
        name=f"genesis-{project_id or 'app'}-{service}",
        config={"region": ctx["region"], "sku": "Basic", "admin_enabled": False},
        project_id=project_id, deployment_id=deployment_id, org_id=org_id,
        dependencies=[f"genesis-{project_id or 'app'}-vnet"],
        estimated_monthly_usd=5.0,
    )


def build_compute(ctx: dict[str, Any], service: str = "api",
                  flavor: str = "containerapps") -> dict[str, Any]:
    """Build a ContainerApps (default) or AKS descriptor."""
    ctx = _ctx(ctx)
    project_id, deployment_id, org_id = _ids(ctx)
    kind = ("azurerm_container_app" if flavor != "aks"
            else "azurerm_kubernetes_cluster")
    svc_name = "containerapps" if flavor != "aks" else "aks"
    return make_descriptor(
        provider=PROVIDER_NAME, service=svc_name, kind=kind,
        name=f"genesis-{project_id or 'app'}-{service}-{svc_name}",
        config={"region": ctx["region"], "replicas": 2,
                "environment": ctx.get("environment", "staging")},
        project_id=project_id, deployment_id=deployment_id, org_id=org_id,
        dependencies=[f"genesis-{project_id or 'app'}-vnet",
                      f"genesis-{project_id or 'app'}-{service}"],
        estimated_monthly_usd=50.0,
    )


def build_database(ctx: dict[str, Any], engine: str = "postgres") -> dict[str, Any]:
    """Build a private Azure Database for PostgreSQL descriptor."""
    ctx = _ctx(ctx)
    project_id, deployment_id, org_id = _ids(ctx)
    return make_descriptor(
        provider=PROVIDER_NAME, service="postgres",
        kind="azurerm_postgresql_flexible_server",
        name=f"genesis-{project_id or 'app'}-db",
        config={"region": ctx["region"], "engine": engine or "postgres",
                "sku": "B_Standard_B1ms", "storage_gb": 32,
                "encrypted": True, "public_access": False},
        project_id=project_id, deployment_id=deployment_id, org_id=org_id,
        dependencies=[f"genesis-{project_id or 'app'}-vnet"],
        estimated_monthly_usd=18.0,
    )


def build_storage(ctx: dict[str, Any]) -> dict[str, Any]:
    """Build an encrypted Blob storage descriptor."""
    ctx = _ctx(ctx)
    project_id, deployment_id, org_id = _ids(ctx)
    return make_descriptor(
        provider=PROVIDER_NAME, service="blob", kind="azurerm_storage_account",
        name=f"genesis-{project_id or 'app'}-assets",
        config={"region": ctx["region"], "encrypted": True,
                "public_blob_access": False, "tls_min": "TLS1_2"},
        project_id=project_id, deployment_id=deployment_id, org_id=org_id,
        estimated_monthly_usd=2.0,
    )


def build_secret(ctx: dict[str, Any]) -> dict[str, Any]:
    """Build a KeyVault descriptor."""
    ctx = _ctx(ctx)
    project_id, deployment_id, org_id = _ids(ctx)
    return make_descriptor(
        provider=PROVIDER_NAME, service="keyvault", kind="azurerm_key_vault",
        name=f"genesis-{project_id or 'app'}-vault",
        config={"region": ctx["region"], "purge_protection": True},
        project_id=project_id, deployment_id=deployment_id, org_id=org_id,
        estimated_monthly_usd=1.0,
    )


def build_monitoring(ctx: dict[str, Any]) -> dict[str, Any]:
    """Build an Azure Monitor alerts descriptor."""
    ctx = _ctx(ctx)
    project_id, deployment_id, org_id = _ids(ctx)
    return make_descriptor(
        provider=PROVIDER_NAME, service="monitor", kind="azurerm_monitor_alerts",
        name=f"genesis-{project_id or 'app'}-alerts",
        config={"region": ctx["region"], "metrics": ["cpu", "latency_p95", "error_rate"]},
        project_id=project_id, deployment_id=deployment_id, org_id=org_id,
        estimated_monthly_usd=3.0,
    )


def build_identity(ctx: dict[str, Any]) -> dict[str, Any]:
    """Build a least-privilege managed-identity descriptor."""
    ctx = _ctx(ctx)
    project_id, deployment_id, org_id = _ids(ctx)
    return make_descriptor(
        provider=PROVIDER_NAME, service="identity",
        kind="azurerm_user_assigned_identity",
        name=f"genesis-{project_id or 'app'}-identity",
        config={"region": ctx["region"], "roles": ["AcrPull", "Monitoring Reader"],
                "admin": False},
        project_id=project_id, deployment_id=deployment_id, org_id=org_id,
        estimated_monthly_usd=0.0,
    )


class _Compute(ComputeFacet):
    def plan(self, config: dict[str, Any], ctx: dict[str, Any]) -> list[dict[str, Any]]:
        return [build_compute(ctx, str(config.get("service") or "api"),
                              str(config.get("flavor") or "containerapps"))]


class _Database(DatabaseFacet):
    def plan(self, config: dict[str, Any], ctx: dict[str, Any]) -> list[dict[str, Any]]:
        return [build_database(ctx, str(config.get("engine") or "postgres"))]


class _Container(ContainerFacet):
    def plan(self, config: dict[str, Any], ctx: dict[str, Any]) -> list[dict[str, Any]]:
        return [build_acr(ctx, str(config.get("service") or "api"))]


class _Storage(StorageFacet):
    def plan(self, config: dict[str, Any], ctx: dict[str, Any]) -> list[dict[str, Any]]:
        return [build_storage(ctx)]


class _Secret(SecretFacet):
    def plan(self, config: dict[str, Any], ctx: dict[str, Any]) -> list[dict[str, Any]]:
        return [build_secret(ctx)]


class _Network(NetworkFacet):
    def plan(self, config: dict[str, Any], ctx: dict[str, Any]) -> list[dict[str, Any]]:
        return [build_vnet(ctx)]


class _Monitoring(MonitoringFacet):
    def plan(self, config: dict[str, Any], ctx: dict[str, Any]) -> list[dict[str, Any]]:
        return [build_monitoring(ctx)]


class AzureProvider(CloudProvider):
    """Azure provider: dry-run plan, fail-closed apply."""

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
        out: list[dict[str, Any]] = [build_vnet(ctx), build_identity(ctx)]
        for svc in sorted(set(str(s) for s in services)):
            out.append(build_acr(ctx, svc))
            out.append(build_compute(ctx, svc, str(arch.get("compute") or "containerapps")))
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
                f"SKIPPED: Azure apply unavailable — {probe.get('reason')}",
                details={"code": "no_credentials", "provider": PROVIDER_NAME,
                         "checked": probe.get("checked", [])},
            )
        raise UnavailableError(
            "SKIPPED: Azure live apply not implemented (ARM deployment out of scope)",
            details={"code": "no_credentials", "provider": PROVIDER_NAME},
        )

    def destroy(self, descriptors: list[dict[str, Any]],
                ctx: dict[str, Any]) -> list[dict[str, Any]]:
        return self.destroy_plan(descriptors)


__all__ = [
    "PROVIDER_NAME", "DEFAULT_REGION", "CAPABILITIES",
    "AzureProvider", "has_credentials", "credential_probe",
    "build_vnet", "build_acr", "build_compute", "build_database",
    "build_storage", "build_secret", "build_monitoring", "build_identity",
]
