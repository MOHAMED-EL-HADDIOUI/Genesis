"""Safe file read/write confined under a project directory."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .base import Tool, ToolLogger


def _resolve(root: Path, rel: str) -> Path:
    candidate = (root / rel).resolve()
    try:
        candidate.relative_to(root.resolve())
    except ValueError:
        raise ValueError(f"path escapes project dir: {rel!r}")
    return candidate


class FileTool(Tool):
    """Read/write/list files strictly under ``root``."""

    name = "file"

    def __init__(self, root: str | Path, logger: ToolLogger | None = None) -> None:
        self.root = Path(root)
        self.logger = logger or ToolLogger()

    def run(self, agent: str, **kwargs: Any) -> dict[str, Any]:
        op = str(kwargs.get("op", "read"))
        rel = str(kwargs.get("path", ""))
        if op == "read":
            return self.read(agent, rel)
        if op == "write":
            return self.write(agent, rel, str(kwargs.get("content", "")))
        if op == "list":
            return self.listdir(agent, rel or ".")
        raise ValueError(f"unknown file op: {op!r}")

    def read(self, agent: str, rel: str, max_bytes: int = 200_000) -> dict[str, Any]:
        """Read a UTF-8 text file under root."""
        target = _resolve(self.root, rel)
        data = target.read_bytes()[:max_bytes].decode("utf-8", "replace")
        self.logger.log(agent, self.name, "read", rel)
        return {"path": rel, "content": data, "bytes": len(data)}

    def write(self, agent: str, rel: str, content: str) -> dict[str, Any]:
        """Write a UTF-8 text file under root (creates parents)."""
        target = _resolve(self.root, rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        self.logger.log(agent, self.name, "write", f"{rel} ({len(content)} chars)")
        return {"path": rel, "bytes": len(content.encode('utf-8')), "ok": True}

    def listdir(self, agent: str, rel: str = ".") -> dict[str, Any]:
        """List directory entries under root."""
        target = _resolve(self.root, rel)
        entries = sorted(p.name + ("/" if p.is_dir() else "") for p in target.iterdir())
        self.logger.log(agent, self.name, "list", rel)
        return {"path": rel, "entries": entries}

    def exists(self, rel: str) -> bool:
        """Return True when ``rel`` exists under root."""
        try:
            return _resolve(self.root, rel).exists()
        except ValueError:
            return False
