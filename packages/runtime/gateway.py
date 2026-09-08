"""Governed tool-call gateway (v0.3 B2).

Every tool invocation flows through :class:`ToolGateway.call`:

  registry ``allowed_tools`` → :class:`PolicyEngine` ``tool-use``
  evaluation → ``executor_fn`` → ``tool_calls`` row + best-effort audit.

Denied calls persist a ``denied`` row and raise
:class:`ToolDeniedError` (a ``PermissionError`` subclass so ``except
PermissionError`` keeps working).
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from typing import Any, Callable

try:
    from packages.tools.base import PermissionError as _BaseToolPermissionError
except ImportError:  # pragma: no cover - fallback when packages/ is on sys.path
    try:
        from tools.base import PermissionError as _BaseToolPermissionError  # type: ignore[no-redef]
    except ImportError:
        _BaseToolPermissionError = PermissionError  # type: ignore[assignment,misc]

try:
    from packages.runtime.policy import PolicyEngine
except ImportError:  # pragma: no cover
    from runtime.policy import PolicyEngine  # type: ignore[no-redef]

try:
    from packages.runtime.registry import registry as _default_registry
except ImportError:  # pragma: no cover
    try:
        from runtime.registry import registry as _default_registry  # type: ignore[no-redef]
    except ImportError:
        _default_registry = None  # type: ignore[assignment]


class ToolDeniedError(_BaseToolPermissionError, PermissionError):
    """Raised when a tool call is denied (registry or policy gate).

    Subclasses both the tools-package ``PermissionError`` and the
    builtin so ``except PermissionError`` catches it either way.
    """


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _gen_id() -> str:
    import uuid

    return uuid.uuid4().hex


def _ensure_tables(conn) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS tool_calls ("
        " id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL DEFAULT '',"
        " workflow_id TEXT NOT NULL DEFAULT '', task_id TEXT NOT NULL DEFAULT '',"
        " agent TEXT NOT NULL DEFAULT '', tool TEXT NOT NULL DEFAULT '',"
        " args_json TEXT NOT NULL DEFAULT '{}', result_summary TEXT NOT NULL DEFAULT '',"
        " duration_ms INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'ok',"
        " created_at TEXT NOT NULL)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS audit_logs ("
        " id TEXT PRIMARY KEY, org_id TEXT NOT NULL DEFAULT '', actor_id TEXT NOT NULL DEFAULT '',"
        " action TEXT NOT NULL, entity TEXT NOT NULL DEFAULT '', entity_id TEXT NOT NULL DEFAULT '',"
        " meta_json TEXT NOT NULL DEFAULT '{}', request_id TEXT NOT NULL DEFAULT '',"
        " created_at TEXT NOT NULL)"
    )


def _audit_best_effort(conn, org_id: str, actor: str, action: str, entity_id: str, meta: dict) -> None:
    try:
        conn.execute(
            "INSERT INTO audit_logs(id, org_id, actor_id, action, entity, entity_id,"
            " meta_json, request_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, '', ?)",
            (
                _gen_id(),
                org_id,
                actor,
                action,
                "tool_call",
                entity_id,
                json.dumps(meta, separators=(",", ":"), default=str),
                _now(),
            ),
        )
        conn.commit()
    except Exception:
        pass


def _resolve_org(conn, org_id: str, project_id: str) -> str:
    if org_id:
        return str(org_id)
    if project_id:
        try:
            row = conn.execute(
                "SELECT org_id FROM projects WHERE id = ?", (str(project_id),)
            ).fetchone()
            if row is not None:
                return str(row[0] or "")
        except Exception:
            pass
    return ""


class ToolGateway:
    """Single choke point for all agent tool invocations."""

    @staticmethod
    def call(
        conn,
        agent: str,
        project_id: str,
        workflow_id: str,
        task_id: str,
        tool_name: str,
        args: dict[str, Any] | None = None,
        executor_fn: Callable[[dict[str, Any]], Any] | None = None,
        org_id: str = "",
        registry=None,
    ) -> Any:
        """Run ``tool_name`` for ``agent`` under registry + policy gates.

        Persists a ``tool_calls`` row (``ok`` / ``denied`` / ``error``)
        and returns the executor result. Denied calls raise
        :class:`ToolDeniedError`; executor exceptions persist an
        ``error`` row and re-raise.
        """
        payload = dict(args or {})
        org = _resolve_org(conn, str(org_id or ""), str(project_id or ""))
        _ensure_tables(conn)
        reg = registry if registry is not None else _default_registry
        started = time.perf_counter()

        def _record(status: str, summary: str) -> str:
            duration_ms = max(1, int((time.perf_counter() - started) * 1000))
            tid = _gen_id()
            try:
                conn.execute(
                    "INSERT INTO tool_calls(id, org_id, project_id, workflow_id, task_id,"
                    " agent, tool, args_json, result_summary, duration_ms, status, created_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        tid,
                        org,
                        str(project_id or ""),
                        str(workflow_id or ""),
                        str(task_id or ""),
                        str(agent or ""),
                        str(tool_name or ""),
                        json.dumps(payload, separators=(",", ":"), default=str),
                        str(summary or "")[:2000],
                        duration_ms,
                        status,
                        _now(),
                    ),
                )
                conn.commit()
            except Exception:
                pass
            return tid

        # --- gate 1: registry allowed_tools --------------------------------
        allowed_tools: list[str] | None = None
        if reg is not None:
            try:
                allowed_tools = list(reg.get(str(agent)).get("allowed_tools") or [])
            except KeyError:
                allowed_tools = None
        if allowed_tools is not None and str(tool_name) not in allowed_tools and "*" not in allowed_tools:
            tid = _record("denied", f"agent {agent!r} may not use tool {tool_name!r}")
            _audit_best_effort(conn, org, str(agent), "tool_call.denied", tid,
                               {"tool": tool_name, "reason": "not in allowed_tools"})
            raise ToolDeniedError(f"agent {agent!r} may not use tool {tool_name!r}")

        # --- gate 2: policy engine ------------------------------------------
        try:
            decision = PolicyEngine(conn, org).evaluate(
                "tool-use",
                {"tool": tool_name, "agent": agent,
                 "environment": payload.get("environment") or payload.get("env") or "development"},
            )
        except Exception:
            decision = {"allowed": True, "reasons": [], "approval_required": False}
        if not decision.get("allowed", True):
            reason = "; ".join(decision.get("reasons") or ["policy denied"]) or "policy denied"
            tid = _record("denied", reason)
            _audit_best_effort(conn, org, str(agent), "tool_call.denied", tid,
                               {"tool": tool_name, "reason": reason})
            raise ToolDeniedError(reason)

        # --- execute ----------------------------------------------------------
        if executor_fn is None:
            def executor_fn(_a: dict[str, Any]) -> dict[str, Any]:  # type: ignore[misc]
                return {"tool": tool_name, "args": dict(_a), "ok": True}

        try:
            result = executor_fn(dict(payload))
        except Exception as exc:
            tid = _record("error", f"{type(exc).__name__}: {exc}")
            _audit_best_effort(conn, org, str(agent), "tool_call.error", tid,
                               {"tool": tool_name, "error": str(exc)[:500]})
            raise
        if isinstance(result, dict):
            summary = json.dumps(result, separators=(",", ":"), default=str)[:2000]
        else:
            summary = str(result)[:2000]
        tid = _record("ok", summary)
        _audit_best_effort(conn, org, str(agent), "tool_call.ok", tid,
                           {"tool": tool_name, "task_id": str(task_id or "")})
        return result


# Module-level alias for convenience.
call_tool = ToolGateway.call

__all__ = ["ToolGateway", "ToolDeniedError", "call_tool"]
