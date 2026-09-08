"""Keyword+signal issue triage into 8 classes (stdlib only).

Kinds: ``bug`` | ``feature`` | ``security`` | ``performance`` |
``documentation`` | ``dependency`` | ``incident`` | ``debt``.

Title hits weigh 2x body hits; severity/priority derive from impact
signals (outage, data loss, CVE/RCE, crash); complexity from length +
refactor/migration signals; components from subsystem keywords; the
recommended agent follows the winning kind.
"""

from __future__ import annotations

import re
from typing import Any

KINDS = ("bug", "feature", "security", "performance",
         "documentation", "dependency", "incident", "debt")

_KEYWORDS: dict[str, tuple[str, ...]] = {
    "bug": ("crash", "error", "exception", "traceback", "broken", "fails",
            "failing", "failure", "wrong", "incorrect", "regression", "bug",
            "stacktrace", "panic", "segfault", "500", "unexpected", "repro"),
    "feature": ("feature", "request", "enhancement", "proposal", "add support",
                "would be nice", "new capability", "add option", "wishlist",
                "improvement", "support for"),
    "security": ("cve", "vulnerability", "vulnerable", "xss", "sqli",
                 "injection", "exploit", "auth bypass", "privilege", "csrf",
                 "ssrf", "rce", "secret leak", "leak secret", "hardcoded",
                 "dos attack", "traversal", "escape"),
    "performance": ("slow", "latency", "timeout", "performance", "p95", "p99",
                    "memory leak", "oom", "out of memory", "cpu", "throughput",
                    "hang", "deadlock", "bottleneck", "regression in speed"),
    "documentation": ("docs", "readme", "typo", "document", "guide",
                      "tutorial", "changelog", "example", "docstring"),
    "dependency": ("dependabot", "upgrade", "outdated", "deprecat", "bump",
                   "dependency", "dependencies", "lockfile", "transitive",
                   "library version", "package version", "pip", "npm"),
    "incident": ("outage", "down", "production", "503", "incident",
                 "pagerduty", "rollback", "hotfix", "sev0", "sev1", "oncall",
                 "on-call", "downtime", "slo breach", "alert firing"),
    "debt": ("refactor", "tech debt", "technical debt", "cleanup", "duplicate",
             "dead code", "flaky", "lint", "mypy", "complexity", "legacy",
             "workaround", "hack", "todo", "code smell"),
}

_CRITICAL = ("outage", "production is down", "production down", "data loss",
             "rce", "remote code", "cve-", "auth bypass", "privilege escalation",
             "sev0", "database down", "all users")
_HIGH = ("crash", "vulnerability", "exploit", "memory leak", "broken",
         "500", "panic", "segfault", "xss", "injection", "deadlock",
         "rollback", "hotfix", "sev1")
_LOW = ("typo", "nit", "minor", "cosmetic", "wording", "comment fix")

_COMPONENTS: dict[str, tuple[str, ...]] = {
    "api": ("api", "endpoint", "rest", "route", "handler"),
    "ui": ("ui", "frontend", "button", "page", "css", "react", "component"),
    "db": ("database", "postgres", "sqlite", "migration", "query", "schema"),
    "auth": ("auth", "login", "jwt", "oauth", "permission", "session"),
    "ci": ("ci", "pipeline", "github actions", "workflow", "runner"),
    "deploy": ("deploy", "release", "rollback", "canary", "helm", "docker"),
    "docs": ("docs", "readme", "guide", "tutorial"),
    "deps": ("dependency", "package", "lockfile", "version", "upgrade"),
    "cache": ("cache", "redis", "memoize"),
    "queue": ("queue", "worker", "celery", "kafka", "retry"),
    "search": ("search", "index", "elasticsearch"),
    "billing": ("billing", "payment", "invoice", "stripe"),
}

_AGENT_FOR_KIND = {
    "bug": "backend-agent", "feature": "backend-agent",
    "security": "security-agent", "performance": "backend-agent",
    "documentation": "docs-agent", "dependency": "devops-agent",
    "incident": "sre-agent", "debt": "backend-agent",
}


def _hits(text: str, words: tuple[str, ...]) -> list[str]:
    found = []
    for w in words:
        if " " in w or "-" in w:
            if w in text:
                found.append(w)
        elif re.search(rf"(?<![a-z0-9]){re.escape(w)}(?![a-z0-9])", text):
            found.append(w)
    return found


def classify_issue(title: str, body: str = "") -> dict[str, Any]:
    """Classify an issue -> kind/priority/severity/complexity/components/agent."""
    t = str(title or "")
    b = str(body or "")
    tl, bl = t.lower(), b.lower()
    scores: dict[str, int] = {}
    matched: dict[str, list[str]] = {}
    for kind in KINDS:
        words = _KEYWORDS[kind]
        th, bh = _hits(tl, words), _hits(bl, words)
        matched[kind] = sorted(set(th + bh))
        scores[kind] = 2 * len(th) + len(bh)
    best = max(scores.values()) if scores else 0
    winners = [k for k in KINDS if scores.get(k, 0) == best and best > 0]
    kind = winners[0] if winners else ("bug" if re.search(r"fail|error|broken|crash", tl + bl)
                                       else "feature")
    if not winners:
        scores[kind] = scores.get(kind, 0) + 1

    combined = f"{tl}\n{bl}"
    if any(s in combined for s in _CRITICAL):
        severity, priority = "critical", "P0"
    elif any(s in combined for s in _HIGH):
        severity, priority = "high", "P1"
    elif any(s in combined for s in _LOW) or kind == "documentation":
        severity, priority = "low", "P3"
    elif kind in ("incident", "security"):
        severity, priority = "high", "P1"
    elif kind in ("debt", "feature"):
        severity, priority = "medium", "P2"
    else:
        severity, priority = "medium", "P2"
    if kind == "documentation" and severity != "low":
        severity, priority = ("low", "P3") if any(s in combined for s in _LOW) else ("medium", "P2")

    total_len = len(t) + len(b)
    if any(s in combined for s in ("rewrite", "migration", "architecture", "redesign")):
        complexity = "XL"
    elif total_len > 1500 or sum(1 for _ in re.finditer(r"\n\s*(?:[-*]|\d+\.)", b)) >= 6:
        complexity = "L"
    elif total_len > 400:
        complexity = "M"
    elif total_len > 80:
        complexity = "S"
    else:
        complexity = "XS"

    components = [c for c, words in _COMPONENTS.items()
                  if _hits(combined, words)][:5]

    return {"kind": kind, "kind_scores": scores, "matched": matched,
            "priority": priority, "severity": severity,
            "complexity": complexity, "components": components,
            "recommended_agent": _AGENT_FOR_KIND[kind],
            "signals": {"title_len": len(t), "body_len": len(b),
                        "total_hits": sum(scores.values())}}
