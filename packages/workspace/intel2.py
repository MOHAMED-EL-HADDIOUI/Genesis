"""Workspace code intelligence v2: symbols, callers, imports, tests, APIs (stdlib only).

:func:`index_workspace` builds the full index; query helpers answer
``where_implemented(name)``, ``callers_of(name)``, and ``what_breaks(path)``
(reverse dependencies + affected tests).
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any

_ROUTE_RE = re.compile(
    r"""@[\w.]+\.(get|post|put|delete|patch)\(\s*["']([^"']+)["']""")
_FLASK_RE = re.compile(r"""\.route\(\s*["']([^"']+)["']""")
_TABLE_RE = re.compile(r"(?i)CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?[\"'`\[]?(\w+)")


def _py_files(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*.py")
                  if "__pycache__" not in p.parts and ".pytest_cache" not in p.parts
                  and p.is_file())


def _caller_label(rel: str, stack: list[str]) -> str:
    return f"{rel}:{stack[-1]}" if stack else f"{rel}:<module>"


def index_workspace(root: str | Path) -> dict[str, Any]:
    """Index ``root`` -> {symbols, callers, imports, tests_map, apis, tables}."""
    base = Path(root)
    symbols: dict[str, dict[str, Any]] = {}
    callers: dict[str, list[str]] = {}
    imports: dict[str, list[str]] = {}
    apis: list[dict[str, Any]] = []
    tables: list[str] = []
    fwd: dict[str, set[str]] = {}
    stems: dict[str, str] = {}
    files = _py_files(base)
    rels = [fp.relative_to(base).as_posix() for fp in files]
    for rel in rels:
        stems.setdefault(Path(rel).stem, rel)

    for fp, rel in zip(files, rels):
        try:
            text = fp.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        mods: set[str] = set()
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError):
            tree = None
        if tree is not None:
            scope: list[str] = []
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for a in node.names:
                        mods.add(a.name.split(".")[0])
                elif isinstance(node, ast.ImportFrom):
                    if node.module:
                        mods.add(node.module.split(".")[0])
                        mods.add(node.module.split(".")[-1])
            # scoped walk for defs + calls
            def _visit(node: ast.AST) -> None:
                for child in ast.iter_child_nodes(node):
                    if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                        kind = ("class" if isinstance(child, ast.ClassDef) else "function")
                        symbols.setdefault(child.name, {"file": rel, "line": child.lineno,
                                                       "kind": kind})
                        scope.append(child.name)
                        _visit(child)
                        scope.pop()
                    elif isinstance(child, ast.Call):
                        name = None
                        if isinstance(child.func, ast.Name):
                            name = child.func.id
                        elif isinstance(child.func, ast.Attribute):
                            name = child.func.attr
                        if name:
                            callers.setdefault(name, [])
                            label = _caller_label(rel, scope)
                            if label not in callers[name]:
                                callers[name].append(label)
                        _visit(child)
                    else:
                        _visit(child)
            _visit(tree)
        imports[rel] = sorted(mods)
        fwd[rel] = {stems[m] for m in mods if m in stems and stems[m] != rel}
        for i, line in enumerate(text.splitlines(), 1):
            m = _ROUTE_RE.search(line)
            if m:
                apis.append({"file": rel, "line": i,
                             "method": m.group(1).upper(), "route": m.group(2)})
                continue
            m2 = _FLASK_RE.search(line)
            if m2:
                apis.append({"file": rel, "line": i, "method": "*", "route": m2.group(1)})
        if "CREATE TABLE" in text.upper():
            for m in _TABLE_RE.finditer(text):
                if m.group(1) not in tables:
                    tables.append(m.group(1))

    for v in callers.values():
        v.sort()
    # reverse deps -> tests map
    rev: dict[str, set[str]] = {r: set() for r in rels}
    for s, deps in fwd.items():
        for d in deps:
            rev.setdefault(d, set()).add(s)

    def _is_test(r: str) -> bool:
        n = Path(r).name
        return n.startswith("test_") or Path(r).stem.endswith("_test")

    tests_map: dict[str, list[str]] = {}
    for rel in rels:
        if _is_test(rel):
            continue
        seen = {rel}
        stack = [rel]
        impacted: set[str] = set()
        while stack:
            cur = stack.pop()
            for dep in rev.get(cur, set()):
                if dep not in seen:
                    seen.add(dep)
                    impacted.add(dep)
                    stack.append(dep)
        stem = Path(rel).stem
        convention = {r for r in rels if _is_test(r) and stem in Path(r).stem}
        tests_map[rel] = sorted({r for r in impacted if _is_test(r)} | convention)

    return {"symbols": symbols, "callers": callers, "imports": imports,
            "tests_map": tests_map, "apis": apis, "tables": sorted(tables)}


def where_implemented(root: str | Path, name: str) -> dict[str, Any] | None:
    """Return {file, line, kind} for symbol ``name`` (None if absent)."""
    return index_workspace(root)["symbols"].get(str(name))


def callers_of(root: str | Path, name: str) -> list[str]:
    """Return sorted caller labels (``file:func``) invoking ``name``."""
    return list(index_workspace(root)["callers"].get(str(name), []))


def what_breaks(root: str | Path, path: str) -> dict[str, Any]:
    """Reverse dependencies of ``path`` + affected tests."""
    idx = index_workspace(root)
    base = Path(root)
    p = str(path)
    try:
        rel = Path(p).relative_to(base).as_posix() if Path(p).is_absolute() else Path(p).as_posix()
    except ValueError:
        rel = Path(p).name
    if rel not in idx["tests_map"]:
        # fall back to stem match
        match = [r for r in idx["tests_map"] if r.endswith(rel) or Path(r).name == Path(rel).name]
        rel = match[0] if match else rel
    dependents = sorted(r for r, deps in idx["imports"].items()
                        if any(rel.endswith(m) or m == Path(rel).stem for m in deps))
    return {"path": rel, "dependents": dependents,
            "affected_tests": idx["tests_map"].get(rel, [])}
