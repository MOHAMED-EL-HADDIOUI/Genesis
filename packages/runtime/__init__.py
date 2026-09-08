"""Agent runtime package (v0.3 workstream B2).

All agent execution funnels through :mod:`packages.runtime.runtime`
(:class:`AgentRuntime`). The legacy factory (``genesis_api.factory``)
and ``packages.agents.runner.execute_agent`` keep working untouched —
they are the *mechanism*; this package is the *governed entry point*
(new code MUST call ``AgentRuntime.run`` so that prompt versioning,
tool gating, policy checks, cost tracking, approvals and evals are
always applied — there is no agent bypass).

Modules:
  registry  — versioned view over ``packages.agents.registry``.
  prompts   — ``prompt_versions`` seeding / lookup.
  policy    — ``PolicyEngine`` + policy CRUD over ``policies`` table.
  gateway   — ``ToolGateway``: allowed-tools + policy gate + audit.
  runtime   — ``AgentRuntime``: end-to-end governed agent execution.
  budget    — cost enforcement (``check_budget``) over ``model_usage``.
"""

from __future__ import annotations

from .registry import AgentRegistry
from .prompts import ensure_prompt_versions, get_prompt
from .policy import PolicyEngine
from .gateway import ToolGateway, ToolDeniedError
from .runtime import AgentRuntime
from .budget import check_budget, enforce_budget, BudgetBlockedError

__all__ = [
    "AgentRegistry",
    "ensure_prompt_versions",
    "get_prompt",
    "PolicyEngine",
    "ToolGateway",
    "ToolDeniedError",
    "AgentRuntime",
    "check_budget",
    "enforce_budget",
    "BudgetBlockedError",
]
