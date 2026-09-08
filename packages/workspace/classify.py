"""Failure classification + agent routing + evidence bundles (stdlib only).

:func:`classify_error` maps ``(stderr, returncode, phase)`` to one of the
canonical categories and a owning agent. :func:`build_evidence` wraps every
repair decision with the command, output, files, patch, and validation that
justify it (evidence-first: no decision without provenance).
"""

from __future__ import annotations

import re
from typing import Any

CATEGORIES = ("SYNTAX", "TYPE", "DEPENDENCY", "BUILD", "TEST", "RUNTIME",
              "DATABASE", "NETWORK", "AUTHENTICATION", "AUTHORIZATION",
              "SECURITY", "CONFIGURATION", "DEPLOYMENT", "PERFORMANCE", "UNKNOWN")

ROUTE_AGENT = {
    "SYNTAX": "backend-agent",
    "TYPE": "backend-agent",
    "DEPENDENCY": "backend-agent",
    "BUILD": "backend-agent",
    "TEST": "testing-agent",
    "RUNTIME": "backend-agent",
    "DATABASE": "database-agent",
    "NETWORK": "deployment-agent",
    "AUTHENTICATION": "security-agent",
    "AUTHORIZATION": "security-agent",
    "SECURITY": "security-agent",
    "CONFIGURATION": "backend-agent",
    "DEPLOYMENT": "deployment-agent",
    "PERFORMANCE": "backend-agent",
    "UNKNOWN": "backend-agent",
}

_RULES: list[tuple[str, list[str]]] = [
    ("SECURITY", [r"hardcoded[_ -]?secret", r"\bsecret\b.*leak", r"private[_ -]?key",
                  r"vulnerability", r"\bCVE\b", r"sql.?injection", r"api[_-]?key.*expos"]),
    ("AUTHENTICATION", [r"\b401\b", r"unauthorized", r"unauthenticated", r"invalid credentials",
                        r"login failed", r"authentication (failed|error|required)", r"bad credentials"]),
    ("AUTHORIZATION", [r"\b403\b", r"forbidden", r"permission denied", r"access denied",
                       r"not allowed", r"authorization (failed|required)", r"role .* required"]),
    ("DATABASE", [r"database", r"sqlite", r"postgres", r"mysql", r"sqlalchemy", r"migration",
                  r"no such table", r"relation .* does not exist", r"operationalerror"]),
    ("DEPENDENCY", [r"ModuleNotFoundError", r"No module named", r"ImportError", r"cannot import",
                    r"\bpip\b", r"requirements", r"package .* not found", r"npm ERR", r"Module .* missing"]),
    ("BUILD", [r"build failed", r"\bdocker\b", r"compilation", r"compiler", r"\blink\b.*fail",
               r"webpack", r"\bvites?\b", r"\btsc\b"]),
    ("SYNTAX", [r"SyntaxError", r"IndentationError", r"invalid syntax", r"expected ':'",
                r"unexpected indent", r"unmatched '\('"]),
    ("TYPE", [r"TypeError", r"\bmypy\b", r"incompatible type", r"expected .* got .*type",
              r"is not of type"]),
    ("TEST", [r"(?-i:FAILED)", r"(?-i:AssertionError)", r"\bassert\b", r"test failed",
              r"(?-i:Expected .* Received)", r"expect\(.*\)\.to", r"\bpytest\b.*(fail|error)"]),
    ("DEPLOYMENT", [r"health check", r"readiness", r"liveness", r"\bprobe\b.*fail",
                    r"\bdeploy", r"rollout", r"CrashLoop", r"ImagePull"]),
    ("CONFIGURATION", [r"\bconfig\b", r"environment variable", r"\byaml\b", r"\btoml\b",
                       r"missing .* env", r"ECONFIG", r"settings.*(missing|invalid)"]),
    ("NETWORK", [r"connection", r"\bnetwork\b", r"\bdns\b", r"refused", r"unreachable",
                 r"reset by peer", r"SSLError", r"\bsocket\b", r"EAI_AGAIN", r"NameResolution"]),
    ("PERFORMANCE", [r"performance", r"too slow", r"latency", r"out of memory",
                     r"\bp95\b", r"timed out", r"\btimeout\b"]),
    ("RUNTIME", [r"Traceback", r"\bError\b", r"exception", r"panic", r"exit code",
                 r"exited with"]),
]

_COMPILED = [(cat, [re.compile(p, re.IGNORECASE) for p in pats]) for cat, pats in _RULES]

_FRONTEND_RE = re.compile(
    r"\.jsx|\.tsx|\.css|\breact\b|\bvue\b|\bangular\b|\bfrontend\b|svelte|tailwind|"
    r"component.*render|innerHTML|document\.write", re.IGNORECASE)


def classify_error(stderr: str, returncode: int, phase: str = "") -> dict[str, str]:
    """Classify a failure; returns ``{category, agent}``.

    Exit code 124 (sandbox timeout kill) maps to PERFORMANCE. Frontend-ish
    output (jsx/tsx/css/React/Vue markers) routes to ``frontend-agent``
    regardless of category.
    """
    text = str(stderr or "")
    if int(returncode or 0) == 124:
        category = "PERFORMANCE"
    else:
        category = "UNKNOWN"
        for cat, patterns in _COMPILED:
            if any(rx.search(text) for rx in patterns):
                category = cat
                break
    agent = ROUTE_AGENT[category]
    if _FRONTEND_RE.search(text):
        agent = "frontend-agent"
    return {"category": category, "agent": agent, "phase": str(phase or "")}


def build_evidence(
    command: Any,
    stderr: str,
    returncode: int,
    phase: str = "",
    files: list[str] | None = None,
    patch: str | None = None,
    validation: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build an evidence bundle tying a decision to its provenance."""
    cls = classify_error(stderr, returncode, phase)
    tail = str(stderr or "")
    return {
        "command": list(command) if isinstance(command, (list, tuple)) else str(command),
        "phase": str(phase or ""),
        "returncode": int(returncode or 0),
        "category": cls["category"],
        "route_agent": cls["agent"],
        "stderr": tail[-4000:],
        "files": list(files or []),
        "patch": (patch or "")[:20000],
        "validation": dict(validation or {}),
    }
