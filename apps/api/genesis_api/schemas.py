"""Pydantic v2 request/response schemas for the Genesis API."""

from __future__ import annotations

from typing import Any, Generic, TypeVar
from pydantic import BaseModel, ConfigDict, EmailStr, Field

T = TypeVar("T")


class RegisterIn(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    email: EmailStr
    password: str = Field(min_length=8, max_length=256)
    display_name: str = Field(default="", max_length=120)
    org_name: str = Field(default="", max_length=120)


class LoginIn(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class UserOut(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    email: str
    display_name: str = ""
    role: str = "member"
    org_id: str | None = None
    is_active: bool = True


class TokenOut(BaseModel):
    model_config = ConfigDict(extra="ignore")

    access_token: str
    token_type: str = "bearer"
    user: UserOut
    org: dict[str, Any] = Field(default_factory=dict)


class ProjectCreate(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=5000)
    idea: str = Field(default="", max_length=5000)
    key: str = Field(default="", max_length=60)
    org_id: str | None = None
    config: dict[str, Any] = Field(default_factory=dict)


class ProjectUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    name: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    config: dict[str, Any] | None = None


class ProjectOut(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    org_id: str
    key: str
    name: str
    description: str = ""
    state: str = "draft"
    status: str = "CREATED"
    current_phase: str = "draft"
    config: dict[str, Any] = Field(default_factory=dict)
    created_by: str | None = None
    created_at: str = ""
    updated_at: str = ""


class RunIn(BaseModel):
    """Body for creating workflow tasks / agent runs / scans."""

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    title: str = Field(default="", max_length=300)
    kind: str = Field(default="task", max_length=60)
    agent: str = Field(default="", max_length=120)
    phase: str = Field(default="", max_length=120)
    status: str = Field(default="", max_length=60)
    input: dict[str, Any] = Field(default_factory=dict)
    meta: dict[str, Any] = Field(default_factory=dict)


class TaskOut(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    project_id: str
    kind: str = "task"
    title: str
    status: str = "pending"
    phase: str = ""
    agent: str = ""
    attempts: int = 0
    error: str = ""
    created_at: str = ""
    updated_at: str = ""


class ArtifactOut(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    project_id: str
    kind: str = "file"
    name: str
    path: str = ""
    size_bytes: int = 0
    sha256: str = ""
    mime: str = "application/octet-stream"
    created_at: str = ""


class IssueOut(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    project_id: str
    severity: str = "medium"
    title: str
    body: str = ""
    status: str = "open"
    source: str = "system"
    created_at: str = ""


class TestRunOut(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    project_id: str
    suite: str
    status: str = "pending"
    passed: int = 0
    failed: int = 0
    skipped: int = 0
    duration_ms: int = 0
    created_at: str = ""


class SecScanOut(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    project_id: str
    scanner: str
    status: str = "pending"
    findings_count: int = 0
    critical: int = 0
    high: int = 0
    medium: int = 0
    low: int = 0
    created_at: str = ""


class DeploymentOut(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    project_id: str
    environment: str = "development"
    status: str = "pending"
    version: str = "v0.0.1"
    url: str = ""
    created_at: str = ""


class DecisionIn(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=300)
    rationale: str = Field(default="", max_length=5000)
    phase: str = Field(default="", max_length=120)


class ErrorDetail(BaseModel):
    model_config = ConfigDict(extra="ignore")

    code: str = "error"
    message: str = ""


class ErrorBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    error: ErrorDetail


class Paginated(BaseModel, Generic[T]):
    model_config = ConfigDict(extra="ignore")

    items: list[T] = Field(default_factory=list)
    total: int = 0
    limit: int = 50
    offset: int = 0
