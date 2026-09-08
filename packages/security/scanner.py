"""Static source scanner: sqli, xss, secrets, command injection, traversal, access."""

from __future__ import annotations

import os
import re
from typing import Any

Finding = dict[str, Any]

_PATTERNS: list[tuple[str, str, str, str, str]] = [
    # (category, severity, regex, message, recommendation)
    ("sqli", "high",
     r"(execute|executemany)\s*\(\s*['\"].*%(s|d)|f['\"].*SELECT\s|\"\"\".*SELECT.*\{",
     "Possible SQL string interpolation; use parameterized queries.",
     "Use parameterized queries / ORM bind parameters."),
    ("sqli", "high",
     r"(\+\s*request\.(args|form|values|json)|query\s*\+\s*\w+)",
     "User input concatenated into a query string.",
     "Use parameterized queries and validate input."),
    ("xss", "medium",
     r"(innerHTML\s*=|document\.write\s*\(|\{\{\s*\w+\s*\|\s*safe\s*\}\})",
     "Unsanitized HTML sink (innerHTML/document.write/template safe filter).",
     "Escape output; use textContent or auto-escaping templates."),
    ("hardcoded_secret", "critical",
     r"(?i)(api[_-]?key|secret|password|passwd|token)\s*[:=]\s*['\"][^'\"]{4,}['\"]",
     "Hardcoded credential or token in source.",
     "Move to environment variables / secret manager; rotate the value."),
    ("command_injection", "high",
     r"(os\.system\s*\(|subprocess\.(call|run|Popen)\s*\([^)]*shell\s*=\s*True|eval\s*\(|exec\s*\()",
     "Dangerous execution primitive (shell=True / eval / os.system).",
     "Avoid shell=True; pass argv lists; never eval untrusted input."),
    ("path_traversal", "high",
     r"(open\s*\([^)]*\+|send_file\s*\(|os\.path\.join\s*\([^)]*request\.)",
     "File path built from runtime input without validation.",
     "Resolve against a base dir and reject paths escaping it."),
    ("broken_access", "medium",
     r"@app\.(get|post|put|delete|patch)\s*\([^)]*\)\s*\n(?:.*\n){0,3}.*def\s+\w+.*:\s*\n(?!(?:.*\n){0,2}.*(auth|login_required|permission|require_))",
     "Route handler without visible auth check.",
     "Add authentication/authorization checks to the handler."),
]

_SECRET_PATTERNS: list[tuple[str, str]] = [
    (r"AKIA[0-9A-Z]{16}", "AWS access key id"),
    (r"xox[baprs]-[A-Za-z0-9-]{10,}", "Slack token"),
    (r"ghp_[A-Za-z0-9]{20,}", "GitHub personal token"),
    (r"sk-(live|test)-[A-Za-z0-9]{8,}", "Stripe-like secret key"),
    (r"(?i)-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----", "Private key block"),
    (r"(?i)(aws_secret|client_secret)\s*[:=]\s*['\"][^'\"]+['\"]", "Generic secret assignment"),
]

_CODE_EXTS = {".py", ".js", ".ts", ".jsx", ".tsx", ".java", ".go", ".rb", ".php", ".html"}
_SKIP_DIRS = {".git", "__pycache__", ".venv", "venv", "node_modules", ".pytest_cache", ".genesis"}
_MAX_BYTES = 500_000


def _iter_files(root: str) -> list[str]:
    out: list[str] = []
    if os.path.isfile(root):
        return [root]
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
        for fn in filenames:
            out.append(os.path.join(dirpath, fn))
    return sorted(out)


def scan_source(path: str) -> list[Finding]:
    """Scan code files under ``path``; returns finding dicts."""
    findings: list[Finding] = []
    for fp in _iter_files(path):
        if os.path.splitext(fp)[1].lower() not in _CODE_EXTS:
            continue
        try:
            if os.path.getsize(fp) > _MAX_BYTES:
                continue
            with open(fp, "r", encoding="utf-8", errors="replace") as fh:
                lines = fh.read().splitlines()
        except OSError:
            continue
        for category, severity, pattern, message, rec in _PATTERNS:
            try:
                rx = re.compile(pattern)
            except re.error:
                continue
            for i, line in enumerate(lines, 1):
                if rx.search(line):
                    findings.append({
                        "category": category, "severity": severity,
                        "file": os.path.relpath(fp, path) if os.path.isdir(path) else fp,
                        "line": i, "message": message,
                        "evidence": line.strip()[:200], "recommendation": rec,
                    })
    return findings


def secret_scan(path: str) -> list[Finding]:
    """Scan all text files for secret-shaped strings."""
    findings: list[Finding] = []
    compiled = [(re.compile(p), label) for p, label in _SECRET_PATTERNS]
    for fp in _iter_files(path):
        try:
            if os.path.getsize(fp) > _MAX_BYTES:
                continue
            with open(fp, "r", encoding="utf-8", errors="replace") as fh:
                content = fh.read()
        except OSError:
            continue
        for rx, label in compiled:
            for m in rx.finditer(content):
                line = content.count("\n", 0, m.start()) + 1
                findings.append({
                    "category": "secret", "severity": "critical",
                    "file": os.path.relpath(fp, path) if os.path.isdir(path) else fp,
                    "line": line, "message": f"Possible secret: {label}.",
                    "evidence": m.group(0)[:40] + "...", "recommendation": "Remove and rotate the secret.",
                })
    return findings


def scan_dependencies(path: str) -> dict[str, Any]:
    """Inventory dependency manifests (no network audit)."""
    manifests = ["requirements.txt", "pyproject.toml", "package.json", "package-lock.json",
                 "Pipfile", "poetry.lock", "go.mod", "Gemfile"]
    base = path if os.path.isdir(path) else os.path.dirname(path)
    found: dict[str, int] = {}
    for mf in manifests:
        fp = os.path.join(base, mf)
        if os.path.exists(fp):
            try:
                found[mf] = os.path.getsize(fp)
            except OSError:
                found[mf] = -1
    return {"manifests": found, "audited": False,
            "note": "offline inventory only; run pip-audit/npm-audit in CI for advisories"}


_RULE_BY_CATEGORY = {
    "hardcoded_secret": "hardcoded-secret",
    "secret": "hardcoded-secret",
    "sqli": "possible-sqli",
    "xss": "possible-xss",
    "command_injection": "possible-command-injection",
    "path_traversal": "possible-path-traversal",
    "broken_access": "possible-broken-access",
}


def scan_text(text: str) -> list[Finding]:
    """Scan an in-memory source string; returns finding dicts.

    Line-oriented counterpart to :func:`scan_source` for callers that
    already hold the content (API payloads, test fixtures). Finding dicts
    carry both ``category`` and the stable ``rule`` slug.
    """
    findings: list[Finding] = []
    content = str(text or "")
    line_patterns = [(re.compile(p), c, s) for c, s, p, _, _ in _PATTERNS]
    try:
        line_patterns += [(re.compile(p), "secret", "critical") for p, _ in _SECRET_PATTERNS]
    except re.error:
        pass
    for i, line in enumerate(content.splitlines(), 1):
        for rx, category, severity in line_patterns:
            try:
                matched = rx.search(line)
            except re.error:
                continue
            if matched:
                findings.append({
                    "rule": _RULE_BY_CATEGORY.get(category, category),
                    "category": category,
                    "severity": severity,
                    "line": i,
                    "text": line.strip()[:120],
                    "evidence": line.strip()[:200],
                    "message": f"{category}: {matched.group(0)[:60]}",
                })
    return findings


#: Backwards-compatible alias probed by external harnesses.
scan = scan_text
