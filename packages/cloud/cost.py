"""Cost estimation, budget guard, and cost monitor (C3).

All rates are *documented estimates* in ``RATE_TABLE`` (USD/month) — offline
math, not live pricing API calls. The guard mirrors the deployment-budget
spec shape ``{project_monthly_cap, deployment_estimate_cap,
approval_threshold}``.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

CURRENCY = "USD"

# Documented estimates (USD/month). Keyed by (provider, service); "default"
# rows apply when a specific service has no row. These are planning estimates
# for small staging workloads, NOT live price-list values.
RATE_TABLE: dict[tuple[str, str], float] = {
    ("aws", "ecs"): 55.0,
    ("aws", "eks"): 150.0,
    ("aws", "ecr"): 5.0,
    ("aws", "rds"): 15.0,
    ("aws", "s3"): 2.0,
    ("aws", "secretsmanager"): 1.0,
    ("aws", "cloudwatch"): 3.0,
    ("aws", "vpc"): 0.0,
    ("aws", "iam"): 0.0,
    ("azure", "containerapps"): 50.0,
    ("azure", "aks"): 140.0,
    ("azure", "acr"): 5.0,
    ("azure", "postgres"): 18.0,
    ("azure", "blob"): 2.0,
    ("azure", "keyvault"): 1.0,
    ("azure", "monitor"): 3.0,
    ("azure", "vnet"): 0.0,
    ("azure", "identity"): 0.0,
    ("gcp", "cloudrun"): 45.0,
    ("gcp", "gke"): 130.0,
    ("gcp", "artifactregistry"): 5.0,
    ("gcp", "cloudsql"): 14.0,
    ("gcp", "gcs"): 2.0,
    ("gcp", "secretmanager"): 1.0,
    ("gcp", "monitoring"): 3.0,
    ("gcp", "vpc"): 0.0,
    ("gcp", "iam"): 0.0,
    ("default", "compute"): 50.0,
    ("default", "database"): 15.0,
    ("default", "storage"): 2.0,
    ("default", "other"): 3.0,
}

# Spec-yaml mirror: monthly caps + approval threshold (USD).
DEFAULT_GUARD = {
    "project_monthly_cap": 500.0,
    "deployment_estimate_cap": 200.0,
    "approval_threshold": 100.0,
}

# CostMonitor categories tracked into the quotas table (kind=cloud).
COST_CATEGORIES = ("compute", "db", "storage", "network", "llm", "ci", "observability")


def rate_for(provider: str, service: str) -> float:
    """Look up the documented estimate rate (falls back to defaults)."""
    key = (str(provider or "").lower(), str(service or "").lower())
    if key in RATE_TABLE:
        return RATE_TABLE[key]
    return RATE_TABLE.get(("default", "other"), 3.0)


class CostEstimator:
    """Per-resource monthly math from the embedded rate table."""

    def estimate(self, descriptors: list[dict[str, Any]]) -> dict[str, Any]:
        """Estimate ``descriptors`` → items + total (pure, offline)."""
        items: list[dict[str, Any]] = []
        total = 0.0
        for desc in descriptors or []:
            provider = str(desc.get("provider") or "")
            service = str(desc.get("service") or "")
            raw = desc.get("estimated_monthly_usd")
            try:
                monthly = float(raw) if raw not in (None, "") else rate_for(provider, service)
            except (TypeError, ValueError):
                monthly = rate_for(provider, service)
            monthly = round(monthly, 2)
            total += monthly
            items.append({
                "resource": str(desc.get("name") or ""),
                "provider": provider,
                "service": service,
                "kind": str(desc.get("kind") or ""),
                "monthly_usd": monthly,
                "estimate": True,
            })
        items.sort(key=lambda i: (i["provider"], i["service"], i["resource"]))
        return {
            "items": items,
            "total_monthly_usd": round(total, 2),
            "currency": CURRENCY,
            "estimates": True,
            "note": "documented rate-table estimates, not live pricing",
        }


class BudgetGuard:
    """Project cap + deployment cap + approval threshold (spec-yaml mirror)."""

    def __init__(
        self,
        project_monthly_cap: float = DEFAULT_GUARD["project_monthly_cap"],
        deployment_estimate_cap: float = DEFAULT_GUARD["deployment_estimate_cap"],
        approval_threshold: float = DEFAULT_GUARD["approval_threshold"],
    ) -> None:
        self.project_monthly_cap = float(project_monthly_cap)
        self.deployment_estimate_cap = float(deployment_estimate_cap)
        self.approval_threshold = float(approval_threshold)

    @classmethod
    def from_spec(cls, spec: dict[str, Any] | None) -> "BudgetGuard":
        """Build from a spec-yaml-shaped dict (missing keys → defaults)."""
        spec = dict(spec or {})
        return cls(
            project_monthly_cap=float(spec.get("project_monthly_cap",
                                               DEFAULT_GUARD["project_monthly_cap"])),
            deployment_estimate_cap=float(spec.get("deployment_estimate_cap",
                                                   DEFAULT_GUARD["deployment_estimate_cap"])),
            approval_threshold=float(spec.get("approval_threshold",
                                              DEFAULT_GUARD["approval_threshold"])),
        )

    def verdict(self, total_monthly_usd: float,
                deployment_estimate_usd: float | None = None) -> dict[str, Any]:
        """Judge ``total`` → ``{allowed, requires_approval, blocked, reasons}``."""
        total = float(total_monthly_usd or 0.0)
        dep_total = float(deployment_estimate_usd
                          if deployment_estimate_usd is not None else total)
        reasons: list[str] = []
        blocked = False
        if total > self.project_monthly_cap:
            blocked = True
            reasons.append(
                f"project total ${total:.2f} exceeds monthly cap ${self.project_monthly_cap:.2f}")
        if dep_total > self.deployment_estimate_cap:
            blocked = True
            reasons.append(
                f"deployment estimate ${dep_total:.2f} exceeds cap "
                f"${self.deployment_estimate_cap:.2f}")
        requires_approval = (not blocked) and (
            total >= self.approval_threshold or dep_total >= self.approval_threshold)
        if requires_approval:
            reasons.append(
                f"estimate ${max(total, dep_total):.2f} meets approval threshold "
                f"${self.approval_threshold:.2f}")
        if not reasons:
            reasons.append("within budget")
        return {
            "allowed": not blocked,
            "blocked": blocked,
            "requires_approval": requires_approval,
            "reasons": reasons,
            "total_monthly_usd": round(total, 2),
            "caps": {
                "project_monthly_cap": self.project_monthly_cap,
                "deployment_estimate_cap": self.deployment_estimate_cap,
                "approval_threshold": self.approval_threshold,
            },
        }


def _ensure_quotas_table(conn) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS quotas ("
        " id TEXT PRIMARY KEY, org_id TEXT NOT NULL,"
        " project_id TEXT NOT NULL DEFAULT '', scope TEXT NOT NULL DEFAULT 'project',"
        " kind TEXT NOT NULL DEFAULT 'llm', limit_value REAL NOT NULL DEFAULT 0,"
        " used_value REAL NOT NULL DEFAULT 0, created_at TEXT NOT NULL,"
        " updated_at TEXT NOT NULL)"
    )


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class CostMonitor:
    """Track cloud spend categories into ``quotas`` rows (kind=cloud)."""

    def track(self, conn, org_id: str, project_id: str,
              breakdown: dict[str, float]) -> dict[str, Any]:
        """Upsert one ``quotas`` row per category. Returns the stored rows."""
        _ensure_quotas_table(conn)
        import uuid

        stored: dict[str, float] = {}
        for category in COST_CATEGORIES:
            try:
                value = float((breakdown or {}).get(category) or 0.0)
            except (TypeError, ValueError):
                value = 0.0
            row = conn.execute(
                "SELECT id FROM quotas WHERE org_id = ? AND project_id = ?"
                " AND scope = 'project' AND kind = ?",
                (str(org_id), str(project_id), f"cloud:{category}"),
            ).fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO quotas(id, org_id, project_id, scope, kind,"
                    " limit_value, used_value, created_at, updated_at)"
                    " VALUES (?, ?, ?, 'project', ?, 0, ?, ?, ?)",
                    (uuid.uuid4().hex, str(org_id), str(project_id),
                     f"cloud:{category}", value, _now(), _now()),
                )
            else:
                conn.execute(
                    "UPDATE quotas SET used_value = ?, updated_at = ? WHERE id = ?",
                    (value, _now(), row[0]),
                )
            stored[category] = value
        try:
            conn.commit()
        except Exception:
            pass
        total = round(sum(stored.values()), 2)
        return {"categories": stored, "total_monthly_usd": total,
                "currency": CURRENCY, "estimates": True}

    def summary(self, conn, org_id: str, project_id: str) -> dict[str, Any]:
        """Read back tracked cloud spend for an org/project."""
        _ensure_quotas_table(conn)
        rows = conn.execute(
            "SELECT kind, used_value FROM quotas WHERE org_id = ? AND project_id = ?"
            " AND kind LIKE 'cloud:%'",
            (str(org_id), str(project_id)),
        ).fetchall()
        categories: dict[str, float] = {}
        for row in rows:
            try:
                kind = str(row["kind"] if "kind" in row.keys() else row[0])
                val = float(row["used_value"] if "used_value" in row.keys() else row[1])
            except Exception:
                continue
            categories[kind.split("cloud:", 1)[-1]] = val
        for category in COST_CATEGORIES:
            categories.setdefault(category, 0.0)
        return {"categories": categories,
                "total_monthly_usd": round(sum(categories.values()), 2),
                "currency": CURRENCY, "estimates": True,
                "raw": json.dumps(categories, sort_keys=True)}


__all__ = [
    "CURRENCY", "RATE_TABLE", "DEFAULT_GUARD", "COST_CATEGORIES",
    "rate_for", "CostEstimator", "BudgetGuard", "CostMonitor",
]
