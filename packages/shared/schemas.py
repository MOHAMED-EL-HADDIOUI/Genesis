"""Pydantic common schemas shared across Genesis packages."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ArtifactMeta(BaseModel):
    """Metadata describing one generated artifact file."""

    kind: str = Field(description="Artifact kind, e.g. doc, code, test, config.")
    name: str = Field(description="Human-readable artifact name.")
    path: str = Field(description="Path relative to the project root.")
    sha256: str = Field(default="", description="Hex SHA-256 of file bytes.")
    size_bytes: int = Field(default=0, ge=0)
    created_by: str = Field(default="factory", description="Agent or stage that created it.")
    created_at: datetime = Field(default_factory=_utcnow)
    meta: dict[str, Any] = Field(default_factory=dict)


class AgentRunOut(BaseModel):
    """Validated output envelope for a single agent execution."""

    agent_name: str
    output: str = Field(description="Primary textual output of the agent.")
    confidence_score: float = Field(default=0.0, ge=0.0, le=1.0)
    tokens_used: int = Field(default=0, ge=0)
    duration_ms: int = Field(default=0, ge=0)
    success: bool = Field(default=True)
    error: str = Field(default="")
    extra: dict[str, Any] = Field(default_factory=dict)


class QualityGateConfig(BaseModel):
    """Threshold configuration for the factory quality gates."""

    min_coverage_pct: float = Field(default=70.0, ge=0.0, le=100.0)
    max_critical_findings: int = Field(default=0, ge=0)
    max_secret_findings: int = Field(default=0, ge=0)
    require_build: bool = Field(default=True)
    require_tests: bool = Field(default=True)
    require_security_scan: bool = Field(default=True)
    require_docs: bool = Field(default=True)
    require_deploy_manifest: bool = Field(default=True)


class QualityGateResult(BaseModel):
    """Result of evaluating one named gate check."""

    name: Literal[
        "build", "tests", "security", "coverage", "critical", "secrets", "docs", "deploy"
    ]
    passed: bool
    detail: str = ""
    data: dict[str, Any] = Field(default_factory=dict)


class GateEvaluation(BaseModel):
    """Aggregate gate evaluation for a project."""

    project_id: str
    passed: bool
    checks: list[QualityGateResult] = Field(default_factory=list)
    evaluated_at: datetime = Field(default_factory=_utcnow)
