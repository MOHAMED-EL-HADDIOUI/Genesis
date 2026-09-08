"""Test-impact analysis via an AST import graph (stdlib only).

:class:`TestImpactAnalyzer` maps a changed file to affected symbols, affected
files (transitive reverse dependencies), and the minimal test set (importing
tests + naming-convention matches). :meth:`full_regression` returns every
test file for the fallback full run.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any


def _module_name(rel: str) -> str:
    p = Path(rel)
    parts = list(p.with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _imports_of(source: str) -> set[str]:
    mods: set[str] = set()
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return mods
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                mods.add(a.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                mods.add(node.module.split(".")[0])
                mods.add(node.module.split(".")[-1])
    return mods


def _defined_symbols(source: str) -> list[dict[str, Any]]:
    syms: list[dict[str, Any]] = []
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return syms
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            syms.append({"name": node.name, "line": node.lineno, "kind": "function"})
        elif isinstance(node, ast.ClassDef):
            syms.append({"name": node.name, "line": node.lineno, "kind": "class"})
    return syms


class TestImpactAnalyzer:
    """Import-graph based impact analysis rooted at ``root``."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    def _py_files(self) -> list[str]:
        out = []
        if not self.root.is_dir():
            return out
        for fp in sorted(self.root.rglob("*.py")):
            if "__pycache__" in fp.parts or ".pytest_cache" in fp.parts:
                continue
            out.append(fp.relative_to(self.root).as_posix())
        return out

    def _is_test(self, rel: str) -> bool:
        name = Path(rel).name
        return name.startswith("test_") or Path(rel).stem.endswith("_test")

    def _graph(self) -> tuple[dict[str, set[str]], dict[str, str]]:
        """Return (forward_deps, module_index)."""
        files = self._py_files()
        index: dict[str, str] = {}  # dotted module -> rel
        stems: dict[str, str] = {}  # stem -> rel (first wins)
        for rel in files:
            index[_module_name(rel)] = rel
            stems.setdefault(Path(rel).stem, rel)
        fwd: dict[str, set[str]] = {}
        cache: dict[str, str] = {}
        for rel in files:
            try:
                text = (self.root / rel).read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = ""
            deps: set[str] = set()
            for mod in _imports_of(text):
                if mod in cache:
                    deps.add(cache[mod])
                    continue
                target = None
                if mod in stems:
                    target = stems[mod]
                else:
                    for dotted, r in index.items():
                        if dotted == mod or dotted.endswith("." + mod):
                            target = r
                            break
                if target is not None and target != rel:
                    cache[mod] = target
                    deps.add(target)
            fwd[rel] = deps
        return fwd, index

    def _reverse(self, fwd: dict[str, set[str]]) -> dict[str, set[str]]:
        rev: dict[str, set[str]] = {k: set() for k in fwd}
        for src, deps in fwd.items():
            for d in deps:
                rev.setdefault(d, set()).add(src)
        return rev

    def _normalize(self, path: str) -> str:
        p = Path(str(path))
        if p.is_absolute():
            try:
                return p.relative_to(self.root).as_posix()
            except ValueError:
                return p.name
        return p.as_posix()

    def full_regression(self) -> list[str]:
        """Every test file under the root (fallback full-suite set)."""
        return sorted(r for r in self._py_files() if self._is_test(r))

    def analyze(self, path: str) -> dict[str, Any]:
        """Impact of changing ``path``: symbols, files, minimal test set."""
        rel = self._normalize(path)
        fwd, _ = self._graph()
        rev = self._reverse(fwd)
        try:
            text = (self.root / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        symbols = _defined_symbols(text)
        # Transitive dependents via reverse deps.
        seen = {rel}
        stack = [rel]
        affected_files: set[str] = set()
        while stack:
            cur = stack.pop()
            for dep in rev.get(cur, set()):
                if dep not in seen:
                    seen.add(dep)
                    affected_files.add(dep)
                    stack.append(dep)
        stem = Path(rel).stem
        convention = {r for r in self._py_files()
                      if self._is_test(r) and stem in Path(r).stem}
        affected_tests = sorted({r for r in affected_files if self._is_test(r)} | convention)
        return {"changed": rel,
                "affected_symbols": symbols,
                "affected_files": sorted(affected_files),
                "affected_tests": affected_tests,
                "minimal": affected_tests}
