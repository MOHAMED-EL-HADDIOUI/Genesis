"""STRIDE threat-model generator (markdown output)."""

from __future__ import annotations


def generate_threat_model(requirements: str) -> str:
    """Build a STRIDE markdown threat model from a requirements string."""
    req = (requirements or "").strip() or "General web service"
    short = req[:600]
    rows = [
        ("Spoofing", "Attacker impersonates a user via stolen credentials.",
         "Enforce strong auth (MFA), short-lived tokens, secure session cookies."),
        ("Tampering", "Attacker modifies API payloads or stored data in transit/at rest.",
         "Validate all input server-side; TLS everywhere; integrity checks on writes."),
        ("Repudiation", "User denies performing a destructive action; logs insufficient.",
         "Append-only audit log with actor, action, timestamp for mutations."),
        ("Information Disclosure", "Sensitive data leaked via API errors or logs.",
         "Minimize PII, redact secrets from logs, generic error messages."),
        ("Denial of Service", "Expensive endpoints abused to exhaust CPU/memory.",
         "Rate limits, request size caps, timeouts, pagination on list endpoints."),
        ("Elevation of Privilege", "User accesses admin functions or other tenants' data.",
         "Authorization checks per object; deny-by-default; tenant scoping."),
    ]
    lines = [
        "# Threat Model (STRIDE)",
        "",
        "## Scope",
        "",
        short,
        "",
        "## Threats",
        "",
        "| # | Category | Threat | Mitigation | Owner |",
        "|---|----------|--------|------------|-------|",
    ]
    for i, (cat, threat, mitigation) in enumerate(rows, 1):
        lines.append(f"| T{i} | {cat} | {threat} | {mitigation} | backend_dev |")
    lines += [
        "",
        "## Assumptions",
        "",
        "- Deployment behind TLS-terminating reverse proxy.",
        "- Secrets provided via environment, never committed.",
        "- Dependencies patched via CI audit job.",
        "",
        "## Next steps",
        "",
        "- Convert each row into a security test case.",
        "- Re-run after architecture changes.",
    ]
    return "\n".join(lines) + "\n"
