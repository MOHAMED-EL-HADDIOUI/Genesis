"""Sentinel error hierarchy for the Genesis factory.

All factory errors derive from :class:`GenesisError` so callers can catch
broadly or narrowly. Each subclass is a small sentinel carrying an optional
machine-readable ``code`` and ``details`` payload.
"""

from __future__ import annotations

from typing import Any


class GenesisError(Exception):
    """Base class for all Genesis factory errors."""

    code: str = "genesis_error"

    def __init__(self, message: str = "", *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message or self.code)
        self.details: dict[str, Any] = dict(details or {})

    def __str__(self) -> str:
        base = super().__str__()
        return base


class NotFoundError(GenesisError):
    """Raised when a project, artifact, agent, or tool is not found."""

    code = "not_found"


class AgentError(GenesisError):
    """Raised when an agent fails to execute or returns invalid output."""

    code = "agent_error"


class ToolError(GenesisError):
    """Raised when a tool invocation fails."""

    code = "tool_error"


class PermissionDeniedError(GenesisError):
    """Raised when an agent attempts a tool/action it may not use."""

    code = "permission_denied"


class BudgetExceededError(GenesisError):
    """Raised when an LLM spend budget check fails."""

    code = "budget_exceeded"


class ProviderError(GenesisError):
    """Raised when an LLM provider call fails."""

    code = "provider_error"


class SecurityViolationError(GenesisError):
    """Raised when a security gate or scanner blocks an action."""

    code = "security_violation"


class SandboxTimeoutError(GenesisError):
    """Raised when sandboxed execution exceeds its timeout."""

    code = "sandbox_timeout"


class GateFailedError(GenesisError):
    """Raised when a quality gate evaluation fails."""

    code = "gate_failed"


class PipelineError(GenesisError):
    """Raised when the factory pipeline cannot complete a stage."""

    code = "pipeline_error"


class ValidationError(GenesisError):
    """Raised when input validation fails."""

    code = "validation_error"
