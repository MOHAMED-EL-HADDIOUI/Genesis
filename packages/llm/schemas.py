"""Typed LLM plan schemas with validation + retry.

Each plan dataclass exposes ``validate() -> (ok, errors)`` so agents get
actionable feedback, and :func:`validate_or_retry` closes the loop: a bad
first draft is fed back to an ``llm_fn(attempt, errors) -> dict`` up to
``max_retries`` times. Stdlib only.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class ArchitecturePlan:
    """High-level system design produced by the architecture agent."""

    summary: str = ""
    components: list[Any] = field(default_factory=list)
    risks: list[Any] = field(default_factory=list)

    def validate(self) -> tuple[bool, list[str]]:
        errors: list[str] = []
        if not str(self.summary or "").strip():
            errors.append("summary is required")
        if not self.components:
            errors.append("components must not be empty")
        return (not errors, errors)


@dataclass
class PatchPlan:
    """File-level change set produced by the implementation agent."""

    summary: str = ""
    files: list[Any] = field(default_factory=list)
    tests: list[Any] = field(default_factory=list)

    def validate(self) -> tuple[bool, list[str]]:
        errors: list[str] = []
        if not self.files:
            errors.append("files must not be empty")
        else:
            for i, f in enumerate(self.files):
                path = f.get("path") if isinstance(f, dict) else getattr(f, "path", "")
                if not str(path or "").strip():
                    errors.append(f"files[{i}].path is required")
        return (not errors, errors)


@dataclass
class TestPlan:
    """Test coverage plan produced by the testing agent."""

    summary: str = ""
    cases: list[Any] = field(default_factory=list)

    def validate(self) -> tuple[bool, list[str]]:
        errors: list[str] = []
        if not self.cases:
            errors.append("cases must not be empty")
        return (not errors, errors)


@dataclass
class DeploymentPlan:
    """Release plan produced by the deployment agent."""

    environment: str = ""
    steps: list[Any] = field(default_factory=list)
    rollback: str = ""

    def validate(self) -> tuple[bool, list[str]]:
        errors: list[str] = []
        if not str(self.environment or "").strip():
            errors.append("environment is required")
        if not self.steps:
            errors.append("steps must not be empty")
        if not str(self.rollback or "").strip():
            errors.append("rollback is required")
        return (not errors, errors)


_PLAN_TYPES = (ArchitecturePlan, PatchPlan, TestPlan, DeploymentPlan)


def _coerce(schema: Any, raw: Any) -> Any:
    """Build ``schema`` from ``raw``, keeping only known fields."""
    if isinstance(raw, schema):
        return raw
    if not isinstance(raw, dict):
        raise TypeError(f"expected dict for {schema.__name__}, got {type(raw).__name__}")
    try:
        import dataclasses as _dc

        known = {f.name for f in _dc.fields(schema)}
    except Exception:
        known = set(raw)
    return schema(**{k: v for k, v in raw.items() if k in known})


def validate_or_retry(
    raw: dict[str, Any],
    schema: Any,
    llm_fn: Callable[[int, list[str]], dict[str, Any]],
    max_retries: int = 2,
) -> tuple[Any | None, int]:
    """Validate ``raw`` against ``schema``; retry via ``llm_fn`` on failure.

    ``llm_fn`` is called as ``llm_fn(attempt_number, errors)`` and must
    return a fresh candidate dict. Returns ``(instance_or_None,
    attempts_made)`` where ``attempts_made`` counts the initial attempt
    plus every retry (so a first-try success yields ``attempts == 1``).
    """
    if schema not in _PLAN_TYPES:
        raise ValueError(f"unknown schema {schema!r}")
    attempts = 0
    candidate: Any = raw
    while True:
        attempts += 1
        try:
            obj = _coerce(schema, candidate)
            ok, errors = obj.validate()
        except (TypeError, ValueError) as exc:
            obj, ok, errors = None, False, [str(exc)]
        if ok:
            return obj, attempts
        if attempts > int(max_retries):
            return None, attempts
        candidate = llm_fn(attempts, errors)
