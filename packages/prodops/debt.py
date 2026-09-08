"""Tech-debt detection, health index, doc drift, change intel. Stdlib only."""

from __future__ import annotations

import ast
import re
from typing import Any

_DUP_MIN_LINES = 6


def _norm_block(lines: list[str]) -> str:
    out = []
    for ln in lines:
        s = re.sub(r"\s+", " ", ln).strip()
        if not s or s.startswith("#"):
            continue
        out.append(s)
    return "\n".join(out)


def _complexity(source: str) -> int:
    """Rough cyclomatic complexity: decision keywords + 1."""
    try:
        tree = ast.parse(source or "")
    except (SyntaxError, ValueError):
        return 0
    score = 1
    for node in ast.walk(tree):
        if isinstance(node, (ast.If, ast.For, ast.AsyncFor, ast.While,
                             ast.ExceptHandler, ast.With, ast.AsyncWith,
                             ast.Assert, ast.BoolOp, ast.comprehension,
                             ast.Match)):
            score += 1
    return score


def _dead_symbols(source: str) -> list[str]:
    """Defs never referenced elsewhere in the same file (heuristic)."""
    try:
        tree = ast.parse(source or "")
    except (SyntaxError, ValueError):
        return []
    defined: list[str] = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef)):
            if not node.name.startswith("_"):
                defined.append(node.name)
    used: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            used.add(node.id)
        elif isinstance(node, ast.Attribute):
            pass
    return [d for d in defined if d not in used]


def detect(files: list[dict[str, Any]]) -> dict[str, Any]:
    """Detect debt → ``{backlog[], health}``.

    Kinds: duplicate | complex | dead | dep | arch | untested | secdebt.
    """
    items = [f for f in (files or []) if isinstance(f, dict)]
    backlog: list[dict[str, Any]] = []

    # duplicate blocks across files
    seen: dict[str, dict[str, Any]] = {}
    for item in items:
        path = str(item.get("path") or "unknown")
        lines = str(item.get("content") or "").splitlines()
        for i in range(len(lines) - _DUP_MIN_LINES + 1):
            block = _norm_block(lines[i:i + _DUP_MIN_LINES])
            if len(block) < 80:
                continue
            if block in seen and seen[block]["path"] != path:
                backlog.append({
                    "kind": "duplicate",
                    "ref": f"{seen[block]['path']}:{seen[block]['line']}"
                           f" ~ {path}:{i + 1}",
                    "weight": 3,
                    "detail": f"repeated {_DUP_MIN_LINES}-line block",
                })
            else:
                seen.setdefault(block, {"path": path, "line": i + 1})

    test_paths = {str(i.get("path") or "") for i in items
                  if re.search(r"(^|/)(test_|.*_test\.py$)", str(i.get("path") or ""))}
    for item in items:
        path = str(item.get("path") or "unknown")
        src = str(item.get("content") or "")
        is_test = path in test_paths
        cx = _complexity(src)
        if cx >= 20 and not is_test:
            backlog.append({"kind": "complex", "ref": path, "weight": 3,
                            "detail": f"complexity ~{cx}"})
        for dead in _dead_symbols(src):
            backlog.append({"kind": "dead", "ref": f"{path}:{dead}",
                            "weight": 1,
                            "detail": f"unreferenced definition {dead}"})
        tag_re = re.compile(r"(?i)\b(TODO|FIXME|HACK|XXX)\b")

        def _has_task_tag(text: str) -> bool:
            for m in tag_re.finditer(text):
                line_start = text.rfind("\n", 0, m.start()) + 1
                line = text[line_start:m.end() + 40]
                low = line.lower()
                # Skip detector/review vocabulary, not real tasks:
                # - lines talking ABOUT markers ("debt marker", "marker added")
                # - regex definitions (re.compile, _RE, (?i) alternations)
                # - slash-paired enumerations ("TODO/FIXME" as vocabulary)
                # - quoted keyword entries ("rule": "todo-note", keyword lists)
                if "marker" in low:
                    continue
                if re.search(r"re\.(compile|search|match|finditer)|_re\b|\(\?i\)", line):
                    continue
                if re.search(r"(TODO|FIXME|HACK|XXX)\s*/\s*(TODO|FIXME|HACK|XXX)", line,
                               re.IGNORECASE):
                    continue
                before = text[line_start:m.start()]
                if before.count('"') % 2 == 1 and (
                        re.search(r"(?i)\b(rule|keyword|signal|pattern|vocab)", line)
                        or line.count('"') >= 6):
                    # Quoted vocabulary: {"rule": "todo-note"} or keyword
                    # lists ("hack", "todo", ...). A lone "TODO: ..." string
                    # is still treated as a real tag (tested).
                    continue
                return True
            return False

        if _has_task_tag(src):
            backlog.append({"kind": "arch", "ref": path, "weight": 1,
                            "detail": "debt marker (task tag)"})
        if re.search(r"(?i)\b(password|passwd|api_key)\s*=\s*['\"][^'\"]+['\"]", src):
            backlog.append({"kind": "secdebt", "ref": path, "weight": 4,
                            "detail": "possible hardcoded credential"})
        dyn_re = re.compile(r"(?<![\w.])(eval|exec)\s*\(|subprocess\.call\s*\(\s*shell\s*=\s*True")
        dyn_hit = False
        for m in dyn_re.finditer(src):
            line_start = src.rfind("\n", 0, m.start()) + 1
            line = src[line_start:m.end() + 20]
            # Skip method definitions/calls and pure comment mentions.
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            if re.match(r"\s*def\s+", line):
                continue
            dyn_hit = True
            break
        if dyn_hit:
            backlog.append({"kind": "secdebt", "ref": path, "weight": 3,
                            "detail": "risky dynamic execution"})
        if (not is_test and path.endswith(".py")
                and not any(t.replace("test_", "").replace("_test.py", ".py")
                            in path or
                            path.replace(".py", "") in t.replace("test_", "")
                            for t in test_paths)
                and "def test_" not in src):
            backlog.append({"kind": "untested", "ref": path, "weight": 2,
                            "detail": "no covering test found"})
        for dep in sorted(set(re.findall(r"^\s*(?:import|from)\s+([A-Za-z_][\w\.]*)",
                                         src, re.MULTILINE))):
            if dep.split(".")[0] not in _stdlib_like():
                backlog.append({"kind": "dep", "ref": f"{path}:{dep}",
                                "weight": 1,
                                "detail": f"third-party/local import {dep}"})
    health = health_index(items, backlog)
    return {"backlog": backlog, "health": health}


def _stdlib_like() -> set[str]:
    try:
        import sys as _sys
        names = set(getattr(_sys, "stdlib_module_names", ()))
        if names:
            return names
    except Exception:
        pass
    return {"os", "sys", "re", "json", "ast", "pathlib", "typing",
            "datetime", "sqlite3", "hashlib", "logging", "uuid",
            "tempfile", "zipfile", "collections", "itertools"}


def health_index(files: list[dict[str, Any]],
                 backlog: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """0-100 health dims + trend note."""
    items = [f for f in (files or []) if isinstance(f, dict)]
    bl = list(backlog or [])
    n = max(1, len(items))
    by_kind: dict[str, int] = {}
    for b in bl:
        by_kind[str(b.get("kind"))] = by_kind.get(str(b.get("kind")), 0) + 1
    total_w = sum(int(b.get("weight", 1)) for b in bl)
    maintainability = max(0.0, 100.0 - (total_w / n) * 8.0)
    cx_vals = [_complexity(str(i.get("content") or "")) for i in items]
    avg_cx = sum(cx_vals) / n
    complexity = max(0.0, 100.0 - max(0.0, avg_cx - 5) * 6.0)
    untested = by_kind.get("untested", 0)
    src_py = max(1, sum(1 for i in items if str(i.get("path", "")).endswith(".py")
                        and "test" not in str(i.get("path", ""))))
    test_conf = max(0.0, 100.0 - (untested / src_py) * 100.0)
    security = max(0.0, 100.0 - by_kind.get("secdebt", 0) * 15.0)
    dep_health = max(0.0, 100.0 - by_kind.get("dep", 0) * 2.0)
    arch_consistency = max(0.0, 100.0 - (by_kind.get("duplicate", 0)
                                         + by_kind.get("arch", 0)) * 8.0)
    doc_quality = 60.0
    if any("README" in str(i.get("path") or "").upper()
           or str(i.get("path", "")).endswith(".md") for i in items):
        doc_quality = 80.0
    dims = {"maintainability": round(maintainability, 1),
            "complexity": round(complexity, 1),
            "test_conf": round(test_conf, 1),
            "security": round(security, 1),
            "dep_health": round(dep_health, 1),
            "arch_consistency": round(arch_consistency, 1),
            "doc_quality": round(doc_quality, 1)}
    overall = round(sum(dims.values()) / len(dims), 1)
    if overall >= 80:
        trend = "healthy: keep the current bar; pay down duplicates opportunistically."
    elif overall >= 60:
        trend = "stable but drifting: schedule debt paydown for top-weight items."
    else:
        trend = "degrading: prioritize secdebt + untested before new features."
    return {**dims, "overall": overall, "trend": trend}


def doc_drift(docs: list[dict[str, Any]],
              code_symbols: list[str]) -> dict[str, Any]:
    """Find doc references with no matching code symbol."""
    syms = {str(s or "").strip() for s in (code_symbols or []) if str(s or "").strip()}
    inconsistencies: list[dict[str, str]] = []
    for doc in (docs or []):
        if not isinstance(doc, dict):
            continue
        content = str(doc.get("content") or "")
        path = str(doc.get("path") or "doc")
        for m in set(re.findall(r"`([A-Za-z_][\w\.]*)`", content)):
            base = m.split(".")[0]
            if syms and base not in syms and m not in syms:
                inconsistencies.append({"doc": path, "symbol": m,
                                        "issue": "documented symbol missing from code"})
        for m in set(re.findall(r"\b([A-Z][A-Za-z0-9_]{3,})\b", content)):
            if syms and m not in syms and len(m) > 5:
                inconsistencies.append({"doc": path, "symbol": m,
                                        "issue": "possible stale endpoint/type reference"})
                if len(inconsistencies) > 50:
                    break
    return {"inconsistencies": inconsistencies,
            "count": len(inconsistencies)}


def change_intel(diff_summary: dict[str, Any] | None = None,
                 files_changed: list[str] | None = None) -> dict[str, Any]:
    """Summarize a deploy diff → blast radius, risk, rollback guidance."""
    d = dict(diff_summary or {})
    files = list(files_changed or d.get("files") or [])
    n = len(files)
    sensitive = [f for f in files if re.search(
        r"(?i)(auth|secret|secur|crypto|migration|deploy|infra|payment)", f)]
    tests = [f for f in files if re.search(r"(?i)test", f)]
    if n == 0:
        risk = "low"
    elif sensitive or n > 20:
        risk = "high"
    elif n > 5:
        risk = "medium"
    else:
        risk = "low"
    return {
        "summary": str(d.get("summary") or f"{n} file(s) changed"),
        "affected": files,
        "risk": risk,
        "sec_impact": ("touches sensitive areas: " + ", ".join(sensitive))
                      if sensitive else "no sensitive paths touched",
        "tests": tests or ["no test files in diff — add coverage"],
        "blast_radius": ("wide" if n > 20 or len(sensitive) > 2
                         else "moderate" if n > 5 or sensitive else "narrow"),
        "rollback": "redeploy previous healthy deployment; verify health_url",
    }
