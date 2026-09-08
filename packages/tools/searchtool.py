"""Regex grep over a project directory."""

from __future__ import annotations

import os
import re
from typing import Any

from .base import Tool, ToolLogger

_SKIP_DIRS = {".git", "__pycache__", ".venv", "venv", "node_modules", ".pytest_cache"}
_MAX_FILE_BYTES = 500_000


class SearchTool(Tool):
    """Search file contents with regex; returns file:line matches."""

    name = "search"

    def __init__(self, root: str, logger: ToolLogger | None = None) -> None:
        self.root = os.path.abspath(root)
        self.logger = logger or ToolLogger()

    def run(self, agent: str, **kwargs: Any) -> dict[str, Any]:
        return self.grep(agent, str(kwargs.get("pattern", "")),
                         include=str(kwargs.get("include", "")),
                         max_hits=int(kwargs.get("max_hits", 100)))

    def grep(self, agent: str, pattern: str, include: str = "", max_hits: int = 100) -> dict[str, Any]:
        """Grep for ``pattern``; ``include`` is an optional suffix filter."""
        rx = re.compile(pattern)
        hits: list[dict[str, Any]] = []
        files_scanned = 0
        for dirpath, dirnames, filenames in os.walk(self.root):
            dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
            for fn in filenames:
                if include and not fn.endswith(include):
                    continue
                fp = os.path.join(dirpath, fn)
                try:
                    if os.path.getsize(fp) > _MAX_FILE_BYTES:
                        continue
                    with open(fp, "r", encoding="utf-8", errors="replace") as fh:
                        files_scanned += 1
                        for i, line in enumerate(fh, 1):
                            if rx.search(line):
                                rel = os.path.relpath(fp, self.root)
                                hits.append({"file": rel, "line": i, "text": line.strip()[:300]})
                                if len(hits) >= max_hits:
                                    break
                    if len(hits) >= max_hits:
                        break
                except OSError:
                    continue
            if len(hits) >= max_hits:
                break
        self.logger.log(agent, self.name, "grep", f"{pattern!r} -> {len(hits)} hits")
        return {"pattern": pattern, "hits": hits, "files_scanned": files_scanned}
