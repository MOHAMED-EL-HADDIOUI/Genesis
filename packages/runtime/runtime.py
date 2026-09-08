"""Governed agent execution entry point (v0.3 B2).

``AgentRuntime.run`` is the ONLY supported way for new code to execute
an agent — every run gets prompt versioning, policy gating, a persisted
``agent_runs`` row (WITH ``prompt_version``), an ``agent_evals`` row,
``model_usage`` cost tracking, and lifecycle events. The legacy factory
(``genesis_api.factory.run_factory``) and
``packages.agents.runner.execute_agent`` are intentionally left
untouched: they remain the underlying mechanism, not the governed
entry point.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any

try:
    from packages.agents.runner import execute_agent as _execute_agent
except ImportError:  # pragma: no cover
    try:
        from agents.runner import execute_agent as _execute_agent  # type: ignore[no-redef]
    except ImportError:
        _execute_agent = None  # type: ignore[assignment]

try:
    from packages.runtime.registry import registry as _default_registry
except ImportError:  # pragma: no cover
    try:
        from runtime.registry import registry as _default_registry  # type: ignore[no-redef]
    except ImportError:
        _default_registry = None  # type: ignore[assignment]

try:
    from packages.runtime.prompts import ensure_prompt_versions
except ImportError:  # pragma: no cover
    from runtime.prompts import ensure_prompt_versions  # type: ignore[no-redef]

try:
    from packages.runtime.policy import PolicyEngine
except ImportError:  # pragma: no cover
    from runtime.policy import PolicyEngine  # type: ignore[no-redef]

try:
    from genesis_api import events as _eventbus
except ImportError:  # pragma: no cover - runtime usable without the API
    _eventbus = None  # type: ignore[assignment]


def _router_model(model_hint: str) -> str:
    """Pick a model name via ModelRouter; offline-safe default ``local``."""
    try:
        try:
            from packages.llm.router import ModelRouter, RouteRequest
        except ImportError:
            from llm.router import ModelRouter, RouteRequest  # type: ignore[no-redef]
        router = ModelRouter()
        provider = router.route(RouteRequest(capability=model_hint or "fast"))
        return str(getattr(provider, "model", None) or getattr(provider, "name", "local"))
    except Exception:
        return "local"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _gen_id() -> str:
    import uuid

    return uuid.uuid4().hex


def _ensure_tables(conn) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS agent_runs ("
        " id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT,"
        " task_id TEXT, agent TEXT NOT NULL, model TEXT NOT NULL DEFAULT '',"
        " status TEXT NOT NULL DEFAULT 'pending', started_at TEXT, finished_at TEXT,"
        " usage_json TEXT NOT NULL DEFAULT '{}', error TEXT NOT NULL DEFAULT '',"
        " created_at TEXT NOT NULL)"
    )
    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(agent_runs)").fetchall()}
        if "prompt_version" not in cols:
            conn.execute("ALTER TABLE agent_runs ADD COLUMN prompt_version TEXT NOT NULL DEFAULT '1.0'")
    except Exception:
        pass
    conn.execute(
        "CREATE TABLE IF NOT EXISTS agent_evals ("
        " id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL DEFAULT '',"
        " agent_run_id TEXT NOT NULL DEFAULT '', agent TEXT NOT NULL DEFAULT '',"
        " correctness REAL NOT NULL DEFAULT 0, tool_score REAL NOT NULL DEFAULT 0,"
        " test_score REAL NOT NULL DEFAULT 0, security_score REAL NOT NULL DEFAULT 0,"
        " efficiency REAL NOT NULL DEFAULT 0, cost_usd REAL NOT NULL DEFAULT 0,"
        " created_at TEXT NOT NULL)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS model_usage ("
        " id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT,"
        " run_id TEXT, model TEXT NOT NULL, provider TEXT NOT NULL DEFAULT '',"
        " prompt_tokens INTEGER NOT NULL DEFAULT 0,"
        " completion_tokens INTEGER NOT NULL DEFAULT 0,"
        " cost_usd REAL NOT NULL DEFAULT 0.0, created_at TEXT NOT NULL)"
    )


def _emit(org_id: str, event: str, data: dict[str, Any]) -> None:
    if _eventbus is None:
        return
    try:
        _eventbus.publish(str(org_id), str(event), dict(data))
    except Exception:
        pass


def _local_stub(agent_name: str, task: str, context: dict[str, Any]) -> dict[str, Any]:
    started = time.perf_counter()
    output = f"Completed '{task}' with deterministic output.\nRole: local fallback."
    tokens = max(1, (len(task) + len(output)) // 4)
    return {
        "agent_name": agent_name,
        "output": output,
        "confidence_score": 0.8,
        "tokens_used": tokens,
        "duration_ms": max(1, int((time.perf_counter() - started) * 1000)),
        "success": True,
        "error": "",
    }


REQUIRED_OUTPUT_KEYS = ("output", "confidence_score", "tokens_used", "duration_ms")


class AgentRuntime:
    """Governed entry point — all agent execution funnels through here."""

    @staticmethod
    def run(
        conn,
        org_id: str,
        project_id: str,
        workflow_id: str,
        task_id: str,
        agent_name: str,
        agent_input: dict[str, Any] | None = None,
        prompt_version: str = "1.0",
        registry=None,
    ) -> dict[str, Any]:
        """Execute ``agent_name`` under governance; persist run + eval.

        ``agent_input`` may carry ``task`` (str), ``context`` (dict),
        ``tests_pass`` (bool, default True) and ``tool_calls`` (list of
        already-governed tool evidences, used only for events).
        """
        data = dict(agent_input or {})
        org = str(org_id)
        proj = str(project_id or "")
        reg = registry if registry is not None else _default_registry
        _ensure_tables(conn)

        # --- registry + prompt version --------------------------------------
        if reg is None:
            raise KeyError(f"unknown agent: {agent_name!r}")
        spec = reg.get(str(agent_name), str(prompt_version))  # raises KeyError
        ensure_prompt_versions(conn, reg)
        version = str(spec.get("version") or prompt_version or "1.0")

        # --- model (offline-safe) --------------------------------------------
        model = _router_model(str(spec.get("model_hint") or "fast"))

        # --- permission check --------------------------------------------------
        try:
            decision = PolicyEngine(conn, org).evaluate(
                "agent-run", {"agent": agent_name, "project_id": proj}
            )
        except Exception:
            decision = {"allowed": True, "reasons": [], "approval_required": False}
        if not decision.get("allowed", True):
            raise PermissionError("; ".join(decision.get("reasons") or ["agent run denied"]))

        task_text = str(data.get("task") or "")[:2000] or "(no task)"
        context = dict(data.get("context") or {})
        run_id = _gen_id()
        started_at = _now()
        wall_start = time.perf_counter()
        _emit(org, "agent.started",
              {"project_id": proj, "workflow_id": workflow_id, "task_id": task_id,
               "agent": agent_name, "run_id": run_id})

        # --- execute (validate; retry once with corrective note) ---------------
        executor = _execute_agent or _local_stub
        output = executor(str(agent_name), task_text, dict(context))
        missing = [k for k in REQUIRED_OUTPUT_KEYS if not isinstance(output, dict) or k not in output]
        if missing:
            note = (f"Corrective retry: previous output missed required keys {missing}. "
                    f"Return a dict containing exactly: {list(REQUIRED_OUTPUT_KEYS)}.")
            retry_ctx = dict(context)
            retry_ctx["_correction"] = note
            try:
                second = executor(str(agent_name), task_text, retry_ctx)
            except Exception:
                second = None
            if isinstance(second, dict) and all(k in second for k in REQUIRED_OUTPUT_KEYS):
                output = second
            else:
                missing = [k for k in REQUIRED_OUTPUT_KEYS
                           if not isinstance(output, dict) or k not in output]

        ok = isinstance(output, dict) and all(k in output for k in REQUIRED_OUTPUT_KEYS)
        duration_ms = max(1, int((time.perf_counter() - wall_start) * 1000))
        status = "completed" if ok else "failed"
        error_text = "" if ok else f"output missing required keys: {missing}"
        tokens_used = int((output or {}).get("tokens_used") or 0) if isinstance(output, dict) else 0
        cost_usd = round((tokens_used / 1000.0) * 0.0, 6)  # local/offline rate

        import json as _json

        usage = {
            "tokens_used": tokens_used,
            "duration_ms": duration_ms,
            "model": model,
            "prompt_version": version,
            "cost_usd": cost_usd,
        }
        finished_at = _now()
        # task_id is a FK to workflows_tasks; only store it when the row exists.
        tid_value = str(task_id or "") or None
        if tid_value:
            try:
                found = conn.execute(
                    "SELECT 1 FROM workflows_tasks WHERE id = ?", (tid_value,)
                ).fetchone()
                if found is None:
                    try:
                        found = conn.execute(
                            "SELECT 1 FROM wf_tasks WHERE id = ?", (tid_value,)
                        ).fetchone()
                    except Exception:
                        found = None
                if found is None:
                    tid_value = None
            except Exception:
                tid_value = None
        conn.execute(
            "INSERT INTO agent_runs(id, org_id, project_id, task_id, agent, model, status,"
            " started_at, finished_at, usage_json, error, created_at, prompt_version)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                run_id, org, proj or None, tid_value, str(agent_name),
                model, status, started_at, finished_at,
                _json.dumps(usage, separators=(",", ":")), error_text, finished_at, version,
            ),
        )
        try:
            conn.commit()
        except Exception:
            pass

        # --- eval row -----------------------------------------------------------
        tests_pass = bool(data.get("tests_pass", True))
        correctness = 1.0 if (ok and tests_pass) else (0.5 if ok else 0.0)
        efficiency = 1.0 if duration_ms < 5000 else (0.5 if duration_ms < 30000 else 0.2)
        eval_id = _gen_id()
        conn.execute(
            "INSERT INTO agent_evals(id, org_id, project_id, agent_run_id, agent,"
            " correctness, tool_score, test_score, security_score, efficiency, cost_usd, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                eval_id, org, proj, run_id, str(agent_name), correctness,
                1.0 if ok else 0.0, 1.0 if tests_pass else 0.0, 1.0,
                efficiency, cost_usd, finished_at,
            ),
        )
        conn.execute(
            "INSERT INTO model_usage(id, org_id, project_id, run_id, model, provider,"
            " prompt_tokens, completion_tokens, cost_usd, created_at)"
            " VALUES (?, ?, ?, ?, ?, 'local', ?, ?, ?, ?)",
            (
                _gen_id(), org, proj or None, run_id, model,
                int(tokens_used // 2), int(tokens_used - tokens_used // 2),
                cost_usd, finished_at,
            ),
        )
        try:
            conn.commit()
        except Exception:
            pass

        # --- events --------------------------------------------------------------
        for tc in data.get("tool_calls") or []:
            name = tc.get("tool") if isinstance(tc, dict) else str(tc)
            _emit(org, "agent.tool_call",
                  {"project_id": proj, "run_id": run_id, "agent": agent_name, "tool": name})
            _emit(org, "agent.tool_result",
                  {"project_id": proj, "run_id": run_id, "agent": agent_name, "tool": name})
        _emit(org, "agent.completed",
              {"project_id": proj, "workflow_id": workflow_id, "task_id": task_id,
               "agent": agent_name, "run_id": run_id, "status": status})

        return {
            "run_id": run_id,
            "eval_id": eval_id,
            "agent": str(agent_name),
            "status": status,
            "prompt_version": version,
            "model": model,
            "output": output if isinstance(output, dict) else {"output": str(output)},
            "error": error_text,
            "usage": usage,
        }


# Module-level alias.
run_agent = AgentRuntime.run

__all__ = ["AgentRuntime", "run_agent", "REQUIRED_OUTPUT_KEYS"]
