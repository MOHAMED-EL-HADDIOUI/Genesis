"""Agent executor: permission check + tool logging + retry + audit."""

from __future__ import annotations

import sqlite3
import time
from typing import Any

from packages.agents.registry import get_agent
from packages.agents.runner import execute_agent
from packages.shared.errors import AgentError, PermissionDeniedError
from packages.tools.base import ToolLogger


def _ensure_table(db: Any) -> None:
    if isinstance(db, (sqlite3.Connection,)) or hasattr(db, "execute"):
        db.execute(
            "CREATE TABLE IF NOT EXISTS agent_runs (id INTEGER PRIMARY KEY AUTOINCREMENT,"
            " ts TEXT NOT NULL, project_id TEXT NOT NULL DEFAULT '', agent TEXT NOT NULL,"
            " success INTEGER NOT NULL DEFAULT 1, confidence REAL NOT NULL DEFAULT 0,"
            " tokens INTEGER NOT NULL DEFAULT 0, duration_ms INTEGER NOT NULL DEFAULT 0,"
            " error TEXT NOT NULL DEFAULT '')"
        )
        try:
            db.commit()
        except Exception:
            pass


class AgentExecutor:
    """Run agents with permission checks, retries, and audit records."""

    def __init__(self, db: Any = None, logger: ToolLogger | None = None) -> None:
        self.db = db
        self.logger = logger or ToolLogger(db if isinstance(db, sqlite3.Connection) else None)

    def _record(self, project_id: str, agent: str, result: dict[str, Any]) -> None:
        if self.db is None or not hasattr(self.db, "execute"):
            return
        try:
            _ensure_table(self.db)
            ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            self.db.execute(
                "INSERT INTO agent_runs (ts, project_id, agent, success, confidence,"
                " tokens, duration_ms, error) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (ts, project_id, agent, 1 if result.get("success") else 0,
                 float(result.get("confidence_score", 0.0)), int(result.get("tokens_used", 0)),
                 int(result.get("duration_ms", 0)), str(result.get("error", ""))[:1000]),
            )
            try:
                self.db.commit()
            except Exception:
                pass
        except Exception:
            pass

    def check_tool_permission(self, agent_name: str, tool: str) -> None:
        """Raise PermissionDeniedError unless ``agent`` may use ``tool``."""
        spec = get_agent(agent_name)
        if tool not in spec["allowed_tools"] and "*" not in spec["allowed_tools"]:
            raise PermissionDeniedError(
                f"agent {agent_name!r} may not use tool {tool!r}",
                details={"agent": agent_name, "tool": tool},
            )

    def run(self, agent_name: str, task: str, context: dict[str, Any] | None = None,
            project_id: str = "", retries: int = 1) -> dict[str, Any]:
        """Execute an agent; retry on failure; always audit-log."""
        # Validate agent exists first (KeyError -> AgentError).
        try:
            get_agent(agent_name)
        except KeyError as exc:
            raise AgentError(str(exc)) from exc
        last_error: Exception | None = None
        for attempt in range(max(1, retries + 1)):
            try:
                result = execute_agent(agent_name, task, context)
                self.logger.log(agent_name, "agent", "run",
                                f"project={project_id} attempt={attempt} ok")
                self._record(project_id, agent_name, result)
                return result
            except Exception as exc:  # noqa: BLE001 - retry then wrap
                last_error = exc
                self.logger.log(agent_name, "agent", "run-fail",
                                f"project={project_id} attempt={attempt} err={exc!r}"[:1500])
        result = {"agent_name": agent_name, "output": "", "confidence_score": 0.0,
                  "tokens_used": 0, "duration_ms": 0, "success": False, "error": str(last_error)}
        self._record(project_id, agent_name, result)
        raise AgentError(f"agent {agent_name!r} failed after retries: {last_error}",
                         details={"agent": agent_name})
