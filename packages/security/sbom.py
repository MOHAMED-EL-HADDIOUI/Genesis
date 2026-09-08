"""Offline SBOM builder (``genesis-sbom-1`` format).

Parses ``import`` statements out of ``.py`` sources with :mod:`ast`
(regex fallback for unparseable files) and classifies each top-level
module as ``stdlib`` / ``third-party`` / ``local``:

- ``stdlib`` — in :data:`sys.stdlib_module_names`.
- ``local`` — matches a module shipped alongside the scanned files
  (file stems / package names in the input set).
- ``third-party`` — everything else.

Unknown metadata stays explicit (``version: "unknown"``,
``license: "unknown"``) rather than guessed. Stdlib only.
"""

from __future__ import annotations

import ast
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:  # Python 3.10+
    import sys as _sys

    _STDLIB: set[str] = set(_sys.stdlib_module_names)  # type: ignore[attr-defined]
except Exception:  # pragma: no cover — very old interpreters
    _STDLIB = {
        "os", "sys", "re", "json", "pathlib", "typing", "datetime", "math",
        "collections", "itertools", "functools", "sqlite3", "hashlib",
        "secrets", "logging", "unittest", "http", "urllib", "ast",
        "subprocess", "tempfile", "uuid", "dataclasses", "enum", "io",
        "shutil", "contextlib", "abc", "copy", "csv", "time", "random",
    }

FORMAT = "genesis-sbom-1"

_IMPORT_RE = re.compile(r"^\s*(?:import|from)\s+([A-Za-z_][A-Za-z0-9_\.]*)", re.MULTILINE)


def _imports_of(source: str) -> set[str]:
    """Return top-level imported module names from ``source``."""
    mods: set[str] = set()
    try:
        tree = ast.parse(source or "")
    except (SyntaxError, ValueError):
        return {m.split(".")[0] for m in _IMPORT_RE.findall(source or "")}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                mods.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                mods.add(node.module.split(".")[0])
    # Never report relative-import ghosts.
    mods.discard("")
    return mods


def _read_root_files(root: str | Path) -> list[dict[str, str]]:
    """Read ``.py`` files under ``root`` into ``[{path, content}]``."""
    base = Path(root)
    out: list[dict[str, str]] = []
    if base.is_file():
        try:
            out.append({"path": base.name, "content": base.read_text(encoding="utf-8", errors="replace")})
        except OSError:
            pass
        return out
    for fp in sorted(base.rglob("*.py")):
        if any(part in {".git", "__pycache__", ".venv", "venv", "node_modules"} for part in fp.parts):
            continue
        try:
            if fp.stat().st_size > 500_000:
                continue
            out.append({
                "path": fp.relative_to(base).as_posix(),
                "content": fp.read_text(encoding="utf-8", errors="replace"),
            })
        except OSError:
            continue
    return out


def build_sbom(files: list[dict[str, Any]] | str | Path) -> dict[str, Any]:
    """Build a ``genesis-sbom-1`` document.

    ``files`` is normally ``[{path, content}]``; a filesystem path (file
    or directory) is also accepted and read defensively. Returns a
    JSON-serializable doc ``{format, components, metadata}`` where each
    component is ``{name, version, source, license, usage}``.
    """
    if isinstance(files, (str, Path)):
        items = _read_root_files(files)
    else:
        items = [
            {"path": str(f.get("path") or "unknown"),
             "content": str(f.get("content") or "")}
            for f in (files or []) if isinstance(f, dict)
        ]
    local = {Path(i["path"]).stem for i in items}
    # A package dir (foo/__init__.py) also makes `foo` local.
    local |= {Path(i["path"]).parts[0] for i in items if "/" in i["path"].replace("\\", "/")}
    usage: dict[str, list[str]] = {}
    for item in items:
        for mod in _imports_of(item["content"]):
            usage.setdefault(mod, []).append(item["path"])
    components = []
    for name in sorted(usage):
        top = name.split(".")[0]
        if top in _STDLIB:
            source = "stdlib"
        elif top in local:
            source = "local"
        else:
            source = "third-party"
        components.append({
            "name": name,
            "version": "unknown",
            "source": source,
            "license": "unknown",
            "usage": sorted(set(usage[name])),
        })
    return {
        "format": FORMAT,
        "components": components,
        "metadata": {
            "tool": "genesis-sbom",
            "format": FORMAT,
            "files": [i["path"] for i in items],
            "file_count": len(items),
            "component_count": len(components),
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        },
    }
