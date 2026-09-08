"""Minimal SaaS billing logic (stdlib-only, runnable)."""

SCHEMA = """
CREATE TABLE IF NOT EXISTS customers(id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL);
CREATE TABLE IF NOT EXISTS subscriptions(id TEXT PRIMARY KEY, customer_id TEXT NOT NULL, plan TEXT NOT NULL);
"""

PLANS = {"free": 0, "pro": 20, "enterprise": 200}


def monthly_bill(plan: str, seats: int) -> int:
    if plan not in PLANS:
        raise ValueError(f"unknown plan: {plan}")
    if seats < 1:
        raise ValueError("seats must be >= 1")
    return PLANS[plan] * seats


def can_use_feature(plan: str, feature: str) -> bool:
    gated = {"sso", "audit-log", "priority-support"}
    if feature in gated:
        return plan == "enterprise"
    return plan in PLANS
