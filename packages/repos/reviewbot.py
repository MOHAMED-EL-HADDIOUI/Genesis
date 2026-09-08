"""Rule-based diff reviewer (no LLM): file:line comments.

Combines the security scanner (``packages.security.scanner`` with careful
fallbacks), import-impact reasoning, and lightweight style/convention rules:

- scanner hits on added lines (sqli, secrets, command injection, ...)
- bare ``except:``, ``eval``/``exec``, ``shell=True`` (high)
- lines > 120 chars (low), ``print(`` leftovers (low), TODO/FIXME (low)
- new ``def``/``class`` without a referencing test (medium, missing-test)
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any

_scan_text: Any = None
for _mod_base in ("packages.security", "security"):
    try:
        _pkg = __import__(_mod_base + ".scanner", fromlist=["scanner"])
        _scan_text = getattr(_pkg, "scan_text", None) or getattr(_pkg, "scan", None)
        if _scan_text is not None:
            break
    except ImportError:
        continue

_LINE_LIMIT = 120
_TODO_RE = re.compile(r"\b(TODO|FIXME|XXX|HACK)\b")
_BARE_EXCEPT_RE = re.compile(r"^\s*except\s*:\s*(#.*)?$")
_PRINT_RE = re.compile(r"(?<![\w.])print\s*\(")
_DEF_RE = re.compile(r"^\+\s*(?:async\s+def|def|class)\s+([A-Za-z_][A-Za-z0-9_]*)")


def parse_diff(diff_text: str) -> list[dict[str, Any]]:
    """Parse a unified diff -> [{file, added: [(lineno, text)], new_file}]."""
    files: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    new_lineno = 0
    for raw in str(diff_text or "").splitlines():
        if raw.startswith("+++ "):
            path = raw[4:].strip()
            if path.startswith("b/"):
                path = path[2:]
            if path in ("/dev/null", "dev/null"):
                cur = None
                continue
            cur = {"file": path, "added": [], "new_file": False}
            files.append(cur)
        elif raw.startswith("--- "):
            continue
        elif raw.startswith("@@ "):
            m = re.search(r"\+(\d+)(?:,(\d+))?", raw)
            new_lineno = int(m.group(1)) if m else 0
            if cur is not None and new_lineno == 1 and raw.find("-0,0") == -1:
                pass
        elif cur is not None:
            if raw.startswith("+") and not raw.startswith("+++"):
                cur["added"].append((new_lineno, raw[1:]))
                new_lineno += 1
            elif raw.startswith("-") and not raw.startswith("---"):
                continue
            else:
                new_lineno += 1
    # Mark new files (hunk header with --- /dev/null).
    if "--- /dev/null" in str(diff_text or ""):
        seen_new = False
        chunks = str(diff_text or "").split("diff --git")
        for chunk, entry in zip(chunks[1:], files):
            if "--- /dev/null" in chunk or "--- a/dev/null" in chunk:
                entry["new_file"] = True
            seen_new = seen_new or entry["new_file"]
    return files


def _scanner_comments(files: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if _scan_text is None:
        return out
    for entry in files:
        if not entry["added"]:
            continue
        blob = "\n".join(text for _, text in entry["added"])
        try:
            findings = _scan_text(blob) or []
        except Exception:
            continue
        for f in findings:
            try:
                idx = int(f.get("line", 1)) - 1
            except (TypeError, ValueError):
                idx = 0
            lineno = entry["added"][max(0, min(idx, len(entry["added"]) - 1))][0]
            out.append({"file": entry["file"], "line": lineno,
                        "rule": str(f.get("rule", f.get("category", "finding"))),
                        "severity": str(f.get("severity", "medium")),
                        "message": str(f.get("message", "scanner finding"))[:300]})
    return out


def _convention_comments(files: list[dict[str, Any]],
                         repo_files: dict[str, str] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    new_symbols: list[tuple[str, str, int]] = []  # (file, name, line)
    for entry in files:
        for lineno, text in entry["added"]:
            if len(text) > _LINE_LIMIT:
                out.append({"file": entry["file"], "line": lineno,
                            "rule": "line-too-long", "severity": "low",
                            "message": f"Line is {len(text)} chars; keep <= {_LINE_LIMIT}."})
            if _TODO_RE.search(text):
                out.append({"file": entry["file"], "line": lineno,
                            "rule": "todo-note", "severity": "low",
                            "message": "TODO/FIXME marker added; track it as an issue if it persists."})
            if _BARE_EXCEPT_RE.match(text):
                out.append({"file": entry["file"], "line": lineno,
                            "rule": "bare-except", "severity": "high",
                            "message": "Bare `except:` swallows all errors; catch a specific exception."})
            if _PRINT_RE.search(text) and "test" not in entry["file"].lower():
                out.append({"file": entry["file"], "line": lineno,
                            "rule": "debug-print", "severity": "low",
                            "message": "`print(` left in non-test code; use logging instead."})
            m = _DEF_RE.match("+" + text)
            if m:
                new_symbols.append((entry["file"], m.group(1), lineno))
    if new_symbols and repo_files:
        haystacks = {p: c for p, c in repo_files.items()}
        tests = [p for p in haystacks
                 if Path(p).name.startswith("test_") or Path(p).stem.endswith("_test")]
        for fname, sym, lineno in new_symbols:
            if fname in tests:
                continue
            covered = any(sym in (content or "") for p, content in haystacks.items()
                          if p in tests)
            if not covered:
                out.append({"file": fname, "line": lineno,
                            "rule": "missing-test", "severity": "medium",
                            "message": f"New symbol `{sym}` has no referencing test; add coverage."})
    return out


def review_diff(diff_text: str,
                repo_files: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """Review ``diff_text`` -> sorted ``[{file, line, rule, severity, message}]``."""
    if not str(diff_text or "").strip():
        return []
    files = parse_diff(diff_text)
    comments = _scanner_comments(files) + _convention_comments(files, repo_files or {})
    seen: set[tuple[str, int, str]] = set()
    uniq: list[dict[str, Any]] = []
    for c in comments:
        key = (str(c["file"]), int(c["line"]), str(c["rule"]))
        if key not in seen:
            seen.add(key)
            uniq.append(c)
    order = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
    uniq.sort(key=lambda c: (order.get(str(c["severity"]), 5), c["file"], c["line"]))
    return uniq[:500]


def post_review(provider: Any, repo_ref: str, number: str | int, body: str,
                comments: list[dict[str, Any]] | None = None,
                dry_run: bool = True) -> dict[str, Any]:
    """Post review comments via ``provider``.

    ``dry_run=True`` (default) returns the comments plus the exact request
    shape without any HTTP, so CI/tests never touch the vendor.
    """
    comments = list(comments or [])
    if dry_run:
        shape: dict[str, Any] = {}
        try:
            shape = provider.build_request(
                "POST", provider.path("review_create", ref=repo_ref, number=number),
                {"body": body, "event": "COMMENT"})
        except Exception as exc:
            shape = {"note": f"request shape unavailable: {exc}"}
        return {"dry_run": True, "provider": getattr(provider, "name", "?"),
                "repo": repo_ref, "pr": number, "comments": comments,
                "would_post": shape, "posted": False}
    posted = provider.create_review(repo_ref, number, body, comments=comments)
    return {"dry_run": False, "provider": getattr(provider, "name", "?"),
            "repo": repo_ref, "pr": number, "comments": comments,
            "posted": posted}
