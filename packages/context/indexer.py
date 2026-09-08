"""Repo indexer: files, symbol names, dependency edges (stdlib only)."""

from __future__ import annotations

import ast
import os
import re
from typing import Any

_SKIP_DIRS = {".git", "__pycache__", ".venv", "venv", "node_modules", ".pytest_cache"}
_IMPORT_RE = re.compile(r"^\s*(?:import|from)\s+([a-zA-Z0-9_\.]+)", re.MULTILINE)


def _symbols_for_py(source: str) -> list[str]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    syms: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            syms.append(node.name)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    syms.append(t.id)
    return syms


def index_repo(root: str) -> dict[str, Any]:
    """Walk ``root``; return {files, symbols, deps} index."""
    files: list[str] = []
    symbols: dict[str, list[str]] = {}
    deps: dict[str, list[str]] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
        for fn in filenames:
            fp = os.path.join(dirpath, fn)
            rel = os.path.relpath(fp, root)
            files.append(rel)
            try:
                if os.path.getsize(fp) > 500_000:
                    continue
                with open(fp, "r", encoding="utf-8", errors="replace") as fh:
                    content = fh.read()
            except OSError:
                continue
            if fn.endswith(".py"):
                syms = _symbols_for_py(content)
                if syms:
                    symbols[rel] = syms
                deps[rel] = sorted(set(_IMPORT_RE.findall(content))[:20])
            elif fn.endswith((".js", ".ts", ".jsx", ".tsx")):
                syms = re.findall(r"(?:function|class|const|let)\s+([A-Za-z0-9_]+)", content)
                if syms:
                    symbols[rel] = sorted(set(syms))[:50]
                deps[rel] = sorted(set(re.findall(r"(?:import|from)\s+['\"]([^'\"]+)['\"]", content)))[:20]
    return {"root": os.path.abspath(root), "files": sorted(files),
            "symbols": symbols, "deps": deps, "file_count": len(files)}
