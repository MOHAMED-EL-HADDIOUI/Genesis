"""Cloud provider ABCs, facet ABCs, descriptors, capability registry (C3).

Every resource descriptor carries ownership labels
``genesis-project`` / ``genesis-deployment`` / ``genesis-org`` so cloud
resources always trace back to their tenant scope.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class UnavailableError(Exception):
    """Raised when a live cloud mutation cannot run (fail-closed).

    Carries machine-readable ``code`` (``"no_credentials"`` when credential
    material is absent) plus a human ``message``. Callers translate this to
    HTTP 409 with ``{code: no_credentials}`` — never a faked success.
    """

    code = "no_credentials"

    def __init__(self, message: str = "", *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message or self.code)
        self.details: dict[str, Any] = dict(details or {})


def ownership_labels(project_id: str, deployment_id: str, org_id: str) -> dict[str, str]:
    """Return the mandatory ownership label set for every descriptor."""
    return {
        "genesis-project": str(project_id or "unknown"),
        "genesis-deployment": str(deployment_id or "none"),
        "genesis-org": str(org_id or "unknown"),
        "genesis-managed": "true",
    }


def make_descriptor(
    *,
    provider: str,
    service: str,
    kind: str,
    name: str,
    config: dict[str, Any] | None = None,
    project_id: str = "",
    deployment_id: str = "",
    org_id: str = "",
    dependencies: list[str] | None = None,
    estimated_monthly_usd: float = 0.0,
) -> dict[str, Any]:
    """Build a resource descriptor with ownership labels always attached."""
    return {
        "provider": str(provider),
        "service": str(service),
        "kind": str(kind),
        "name": str(name),
        "config": dict(config or {}),
        "labels": ownership_labels(project_id, deployment_id, org_id),
        "dependencies": list(dependencies or []),
        "estimated_monthly_usd": float(estimated_monthly_usd or 0.0),
        "action": "create",
    }


class CapabilityRegistry:
    """Per-provider ``{service: [actions]}`` capability map."""

    def __init__(self, capabilities: dict[str, list[str]]) -> None:
        self._caps: dict[str, list[str]] = {
            str(svc): sorted(set(str(a) for a in acts)) for svc, acts in capabilities.items()
        }

    def services(self) -> list[str]:
        """Return sorted service names."""
        return sorted(self._caps)

    def actions(self, service: str) -> list[str]:
        """Return allowed actions for ``service`` (empty when unknown)."""
        return list(self._caps.get(str(service), []))

    def supports(self, service: str, action: str) -> bool:
        """Return True when ``action`` is allowed on ``service``."""
        return str(action) in self._caps.get(str(service), [])

    def to_dict(self) -> dict[str, list[str]]:
        """Return a plain-dict copy of the registry."""
        return {svc: list(acts) for svc, acts in self._caps.items()}


# ---------------------------------------------------------------------------
# Facet ABCs — each dry-run plan() returns resource descriptors, no I/O.
# ---------------------------------------------------------------------------

class ComputeFacet(ABC):
    """Compute resources (VMs / serverless container hosts)."""

    @abstractmethod
    def plan(self, config: dict[str, Any], ctx: dict[str, Any]) -> list[dict[str, Any]]:
        """Return compute resource descriptors (dry-run, no I/O)."""


class DatabaseFacet(ABC):
    """Managed database resources."""

    @abstractmethod
    def plan(self, config: dict[str, Any], ctx: dict[str, Any]) -> list[dict[str, Any]]:
        """Return database resource descriptors (dry-run, no I/O)."""


class ContainerFacet(ABC):
    """Container registry / orchestration resources."""

    @abstractmethod
    def plan(self, config: dict[str, Any], ctx: dict[str, Any]) -> list[dict[str, Any]]:
        """Return container resource descriptors (dry-run, no I/O)."""


class StorageFacet(ABC):
    """Object/blob storage resources (always encrypted-at-rest)."""

    @abstractmethod
    def plan(self, config: dict[str, Any], ctx: dict[str, Any]) -> list[dict[str, Any]]:
        """Return storage resource descriptors (dry-run, no I/O)."""


class SecretFacet(ABC):
    """Managed secret-store resources."""

    @abstractmethod
    def plan(self, config: dict[str, Any], ctx: dict[str, Any]) -> list[dict[str, Any]]:
        """Return secret-store descriptors (dry-run, no I/O)."""


class NetworkFacet(ABC):
    """VPC / subnet / firewall resources (no open ingress by default)."""

    @abstractmethod
    def plan(self, config: dict[str, Any], ctx: dict[str, Any]) -> list[dict[str, Any]]:
        """Return network resource descriptors (dry-run, no I/O)."""


class MonitoringFacet(ABC):
    """Metrics / logs / alert resources."""

    @abstractmethod
    def plan(self, config: dict[str, Any], ctx: dict[str, Any]) -> list[dict[str, Any]]:
        """Return monitoring descriptors (dry-run, no I/O)."""


class CloudProvider(ABC):
    """Abstract cloud provider: dry-run plan + fail-closed apply."""

    name: str = "unknown"
    default_region: str = ""

    @abstractmethod
    def capabilities(self) -> dict[str, list[str]]:
        """Return ``{service: [actions]}`` for this provider."""

    @abstractmethod
    def credential_probe(self) -> dict[str, Any]:
        """Return ``{provider, ok, reason, checked}``; never raises."""

    @abstractmethod
    def plan(
        self, architecture: dict[str, Any], ctx: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """Dry-run: architecture → resource descriptors (no I/O)."""

    @abstractmethod
    def apply(
        self, descriptors: list[dict[str, Any]], ctx: dict[str, Any]
    ) -> dict[str, Any]:
        """Live apply; MUST raise :class:`UnavailableError` without creds."""

    @abstractmethod
    def destroy(
        self, descriptors: list[dict[str, Any]], ctx: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """Dry-run destroy plan (reverse dependency order, no I/O)."""

    # -- shared helpers ----------------------------------------------------

    def registry(self) -> CapabilityRegistry:
        """Return this provider's capability registry."""
        return CapabilityRegistry(self.capabilities())

    def destroy_plan(
        self, descriptors: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Build a reversed destroy plan from ``descriptors`` (pure)."""
        out: list[dict[str, Any]] = []
        for desc in reversed(list(descriptors or [])):
            item = dict(desc)
            item["action"] = "destroy"
            out.append(item)
        return out


__all__ = [
    "UnavailableError",
    "ownership_labels",
    "make_descriptor",
    "CapabilityRegistry",
    "ComputeFacet",
    "DatabaseFacet",
    "ContainerFacet",
    "StorageFacet",
    "SecretFacet",
    "NetworkFacet",
    "MonitoringFacet",
    "CloudProvider",
]
