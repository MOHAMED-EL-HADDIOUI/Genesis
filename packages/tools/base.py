"""Tool ABC, permission error, and audit logger."""

from __future__ import annotations

import abc
import json
import os
import sqlite3
import time
from typing import Any


class PermissionError(Exception):
    """Raised when an agent may not use a tool (distinct from builtin)."""


class ToolResult(dict[str, Any]):
    """Dict subclass marking tool outputs (adds no behavior, aids typing)."""


class Tool(abc.ABC):
    """Abstract tool with a permission gate."""

    name: str = "tool"

    @abc.abstractmethod
    def run(self, agent: str, **kwargs: Any) -> dict[str, Any]:
        """Execute the tool on behalf of ``agent``."""
        raise NotImplementedError

    def check_permission(self, agent: str, allowed_tools: list[str]) -> None:
        """Raise PermissionError unless this tool is allowed for the agent."""
        if self.name not in allowed_tools and "*" not in allowed_tools:
            raise PermissionError(f"agent {agent!r} may not use tool {self.name!r}")


class ToolLogger:
    """Append-only audit logger (sqlite table + JSONL mirror)."""

    def __init__(self, db: Any = None, log_dir: str = "audit_logs") -> None:
        self.db = db
        self.log_dir = log_dir

    def _ensure_table(self) -> None:
        if isinstance(self.db, sqlite3.Connection) or hasattr(self.db, "execute"):
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS audit_logs (id INTEGER PRIMARY KEY AUTOINCREMENT,"
                " ts TEXT NOT NULL, agent TEXT NOT NULL, tool TEXT NOT NULL,"
                " action TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '')"
            )
            try:
                self.db.commit()
            except Exception:
                pass

    def log(self, agent: str, tool: str, action: str, detail: str = "") -> dict[str, Any]:
        """Write one audit record; never raises."""
        ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        record = {"ts": ts, "agent": agent, "tool": tool, "action": action, "detail": detail[:2000]}
        try:
            self._ensure_table()
            if self.db is not None and hasattr(self.db, "execute"):
                self.db.execute(
                    "INSERT INTO audit_logs (ts, agent, tool, action, detail) VALUES (?, ?, ?, ?, ?)",
                    (ts, agent, tool, action, detail[:2000]),
                )
                try:
                    self.db.commit()
                except Exception:
                    pass
        except Exception:
            pass
        try:
            os.makedirs(self.log_dir, exist_ok=True)
            with open(os.path.join(self.log_dir, "tool_audit.jsonl"), "a", encoding="utf-8") as fh:
                fh.write(json.dumps(record) + "\n")
        except Exception:
            pass
        return record
