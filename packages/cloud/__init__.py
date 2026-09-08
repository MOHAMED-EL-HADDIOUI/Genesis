"""Genesis cloud workstream C3 (v0.4): provider abstractions + plan + cost + terraform.

Stdlib only. No cloud SDKs are imported anywhere in this package. Live
``apply()`` paths fail closed via :class:`UnavailableError` when credentials
are absent, so every offline test path is honest dry-run only.

Note on HTTPS signing: per-request SigV4 / Azure AD / GCP OAuth signing over
``urllib`` is out of scope for v0.4 — providers document the shape they would
call instead of performing unsigned mutations.
"""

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
    ownership_labels,
)
from .cost import BudgetGuard, CostEstimator, CostMonitor
from .plan import build_plan, plan_hash
from .terraform import (
    generate,
    policy_validate,
    terraform_available,
    validate_hcl,
)

__all__ = [
    "CloudProvider",
    "ComputeFacet",
    "ContainerFacet",
    "DatabaseFacet",
    "MonitoringFacet",
    "NetworkFacet",
    "SecretFacet",
    "StorageFacet",
    "UnavailableError",
    "make_descriptor",
    "ownership_labels",
    "BudgetGuard",
    "CostEstimator",
    "CostMonitor",
    "build_plan",
    "plan_hash",
    "generate",
    "policy_validate",
    "terraform_available",
    "validate_hcl",
]
