"""Change risk scoring 0-100 with low|medium|high|critical bands. Stdlib only."""

from __future__ import annotations

from typing import Any


def _num(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def score(change: dict[str, Any]) -> dict[str, Any]:
    """Score a change dict ``{files, services, sensitive, migration,
    incident_rate, test_conf, agent_conf}``.

    Returns ``{score, band, approval_required, approval, factors}``.
    ``high``/``critical`` require approval (approval payload included).
    """
    c = dict(change or {})
    try:
        n_files = len(c.get("files")) if isinstance(c.get("files"), list) else int(c.get("files", 0) or 0)
    except (TypeError, ValueError):
        n_files = 0
    try:
        n_services = len(c.get("services")) if isinstance(c.get("services"), list) else int(c.get("services", 0) or 0)
    except (TypeError, ValueError):
        n_services = 0
    sensitive = bool(c.get("sensitive"))
    migration = bool(c.get("migration"))
    incident_rate = _num(c.get("incident_rate", 0.0))
    test_conf = _num(c.get("test_conf", 0.5))
    agent_conf = _num(c.get("agent_conf", 0.5))

    total = 0.0
    factors: list[str] = []
    files_pts = min(20.0, n_files * 2.0)
    total += files_pts
    if files_pts:
        factors.append(f"{n_files} files (+{files_pts:.0f})")
    svc_pts = min(20.0, n_services * 10.0)
    total += svc_pts
    if svc_pts:
        factors.append(f"{n_services} services (+{svc_pts:.0f})")
    if sensitive:
        total += 25.0
        factors.append("touches sensitive scope (+25)")
    if migration:
        total += 15.0
        factors.append("includes migration (+15)")
    inc_pts = min(15.0, max(0.0, incident_rate) * 100.0 * 0.2)
    total += inc_pts
    if inc_pts:
        factors.append(f"incident rate {incident_rate} (+{inc_pts:.0f})")
    test_pts = max(0.0, (1.0 - max(0.0, min(1.0, test_conf)))) * 15.0
    total += test_pts
    if test_pts >= 5:
        factors.append(f"low test confidence {test_conf} (+{test_pts:.0f})")
    agent_pts = max(0.0, (1.0 - max(0.0, min(1.0, agent_conf)))) * 10.0
    total += agent_pts
    if agent_pts >= 5:
        factors.append(f"low agent confidence {agent_conf} (+{agent_pts:.0f})")

    pts = int(max(0, min(100, round(total))))
    if pts >= 80:
        band = "critical"
    elif pts >= 60:
        band = "high"
    elif pts >= 30:
        band = "medium"
    else:
        band = "low"
    approval_required = band in ("high", "critical")
    approval: dict[str, Any] | None = None
    if approval_required:
        approval = {
            "kind": "risk-gate",
            "title": f"Risk-gated change ({band}, score {pts})",
            "risk": band,
            "reason": "; ".join(factors) or "risk score above threshold",
            "quorum": 2 if band == "critical" else 1,
        }
    return {"score": pts, "band": band,
            "approval_required": approval_required,
            "approval": approval, "factors": factors}
