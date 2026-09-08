"""Deterministic local agent runner (no network)."""

from __future__ import annotations

import hashlib
import time
from typing import Any

from packages.shared.errors import AgentError

from .registry import AGENTS, get_agent

_TEMPLATES: dict[str, str] = {
    "orchestrator": "Orchestration plan for '{task}': stages [generate, test, review, security, fix, validate, deploy].",
    "requirements_analyst": "# PRD: {task}\n## Overview\n{task} scoped minimally.\n## Requirements\n1. REQ-001: core flow works\n2. REQ-002: errors handled\n## Acceptance\n- happy path passes\n- edge cases covered",
    "planner": "Task plan for '{task}': 1) spec 2) implement 3) test 4) review 5) secure 6) deploy.",
    "architect": "# Architecture for {task}\nComponents: api, core, tests. Data flow: request -> handler -> store -> response.",
    "backend_dev": "Implemented backend stub for '{task}' with typed handlers and error paths.",
    "frontend_dev": "Built frontend stub for '{task}' with loading/error/success states.",
    "api_designer": "openapi: 3.0.3\ninfo:\n  title: {task}\npaths:\n  /health:\n    get:\n      responses:\n        '200':\n          description: ok",
    "db_designer": "CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT NOT NULL); -- {task}",
    "test_engineer": "Wrote pytest suite for '{task}': test_happy, test_edge, test_error.",
    "qa_reviewer": "QA verdict for '{task}': APPROVE with 0 blocking findings (deterministic review).",
    "code_reviewer": "Code review for '{task}': no placeholders; types present; APPROVE.",
    "security_auditor": "Security audit for '{task}': 0 critical assumed pre-scan; run scanner for evidence.",
    "threat_modeler": "# Threat model (STRIDE) for {task}\n| Threat | Category | Mitigation |",
    "fixer": "Fix attempt for '{task}': reproduced, patched minimally, re-verified.",
    "devops_engineer": "Dockerfile drafted for '{task}': python:3.12-slim, non-root, pip install, CMD pytest.",
    "deployment_agent": "Deployment staged for '{task}': manifest written, gates pending.",
    "doc_writer": "# Docs for {task}\nRun: `pytest -q`. Build: `docker build .`.",
    "ux_designer": "UX spec for '{task}': pages [home, detail]; states loading/empty/error/success.",
    "context_manager": "Relevant context for '{task}': top files ranked by overlap.",
    "monitor": "Monitoring for '{task}': health=/health; alerts on 5xx>1%, p95>500ms.",
    "billing_analyst": "Spend note for '{task}': local run, $0.00 attributed.",
    "release_manager": "Release checklist for '{task}': gates green -> tag v0.1.0 -> deploy.",
}


def _confidence(agent_name: str, task: str) -> float:
    digest = hashlib.sha256(f"{agent_name}:{task}".encode()).hexdigest()
    return 0.70 + (int(digest[:4], 16) % 26) / 100.0  # 0.70..0.95 deterministic


def execute_agent(agent_name: str, task: str, context: dict[str, Any] | None = None) -> dict[str, Any]:
    """Execute ``agent_name`` locally and deterministically.

    Returns a dict with ``confidence_score``, ``output``, ``tokens_used``,
    ``duration_ms`` plus ``agent_name``/``success`` metadata.
    """
    spec = AGENTS.get(agent_name)
    if spec is None:
        raise AgentError(f"unknown agent: {agent_name!r}", details={"agent": agent_name})
    ctx = dict(context or {})
    started = time.perf_counter()
    template = _TEMPLATES.get(agent_name, "Completed '{task}' with deterministic output.")
    short_task = (task or "").strip()[:300] or "(no task)"
    output = template.format(task=short_task)
    if ctx:
        keys = ", ".join(sorted(str(k) for k in ctx.keys())[:8])
        output += f"\nContext keys: {keys}."
    output += f"\nRole: {spec['role']}."
    tokens_used = max(1, (len(short_task) + len(output)) // 4)
    duration_ms = max(1, int((time.perf_counter() - started) * 1000))
    return {
        "agent_name": agent_name,
        "output": output,
        "confidence_score": round(_confidence(agent_name, short_task), 3),
        "tokens_used": tokens_used,
        "duration_ms": duration_ms,
        "success": True,
        "error": "",
        "model_hint": spec["model_hint"],
    }


def list_agents() -> list[str]:
    """Return sorted registered agent names."""
    return sorted(AGENTS.keys())


__all__ = ["execute_agent", "list_agents", "get_agent"]
