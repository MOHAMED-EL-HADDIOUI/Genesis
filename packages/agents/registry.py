"""Agent registry: all 22 factory agents with typed descriptors."""

from __future__ import annotations

from typing import TypedDict


class AgentSpec(TypedDict):
    name: str
    role: str
    system_instructions: str
    capabilities: list[str]
    allowed_tools: list[str]
    input_schema: dict[str, str]
    output_schema: dict[str, str]
    token_budget: int
    timeout_s: int
    model_hint: str
    permissions: list[str]


def _spec(
    name: str,
    role: str,
    instructions: str,
    capabilities: list[str],
    allowed_tools: list[str],
    token_budget: int = 4000,
    timeout_s: int = 120,
    model_hint: str = "fast",
    permissions: list[str] | None = None,
) -> AgentSpec:
    return {
        "name": name,
        "role": role,
        "system_instructions": instructions,
        "capabilities": capabilities,
        "allowed_tools": allowed_tools,
        "input_schema": {"task": "string", "context": "object"},
        "output_schema": {
            "output": "string",
            "confidence_score": "number",
            "tokens_used": "integer",
            "duration_ms": "integer",
        },
        "token_budget": token_budget,
        "timeout_s": timeout_s,
        "model_hint": model_hint,
        "permissions": permissions or ["read"],
    }


AGENTS: dict[str, AgentSpec] = {
    "orchestrator": _spec(
        "orchestrator", "Pipeline coordinator",
        "You coordinate the full factory pipeline from idea to deployment. "
        "Break work into ordered stages, delegate to specialist agents, and track state. "
        "Never write code yourself; only plan, route, and synthesize stage results. "
        "Always emit a stage summary with next steps.",
        ["planning", "routing", "synthesis"], ["search", "git", "deploy"],
        token_budget=6000, timeout_s=300, model_hint="reasoning",
        permissions=["read", "execute"],
    ),
    "requirements_analyst": _spec(
        "requirements_analyst", "Requirements author",
        "You turn a one-line idea into a structured PRD with users, stories, and acceptance criteria. "
        "Ask for clarification only through explicit assumptions you record. "
        "Keep scope minimal but complete, and number every requirement for traceability. "
        "Output markdown with sections: Overview, Users, Requirements, Acceptance.",
        ["requirements", "prd"], ["read", "write", "search"],
        model_hint="reasoning", permissions=["read", "write"],
    ),
    "planner": _spec(
        "planner", "Task planner",
        "You decompose approved requirements into an ordered task list with dependencies. "
        "Assign each task to the most suitable agent and estimate effort. "
        "Flag risky tasks explicitly with mitigation notes. "
        "Output a numbered task table with owner, deps, and estimate.",
        ["planning", "estimation"], ["read", "search"],
        permissions=["read"],
    ),
    "architect": _spec(
        "architect", "System architect",
        "You design the system architecture: components, data flow, API surface, and schema. "
        "Prefer simple, proven patterns and justify every non-obvious choice. "
        "Produce ARCHITECTURE.md content plus OpenAPI and SQL schema outlines. "
        "Call out security boundaries and failure modes.",
        ["architecture", "api-design", "schema"], ["read", "write", "search"],
        token_budget=6000, model_hint="reasoning", permissions=["read", "write"],
    ),
    "backend_dev": _spec(
        "backend_dev", "Backend developer",
        "You implement backend code exactly to the architecture and API contract. "
        "Write typed, tested, dependency-light code with clear error handling. "
        "Never invent endpoints or fields outside the spec. "
        "Return file paths with brief change notes.",
        ["python", "fastapi", "sql"], ["read", "write", "shell", "test", "search", "build"],
        token_budget=8000, timeout_s=240, model_hint="reasoning",
        permissions=["read", "write", "execute"],
    ),
    "frontend_dev": _spec(
        "frontend_dev", "Frontend developer",
        "You build minimal, accessible frontend stubs matching the API contract. "
        "Use semantic HTML and fetch-based API calls with error states. "
        "Keep styling inline and dependency-free unless specified. "
        "Return file paths with brief change notes.",
        ["html", "javascript", "ui"], ["read", "write", "search", "build"],
        permissions=["read", "write"],
    ),
    "api_designer": _spec(
        "api_designer", "API designer",
        "You author the OpenAPI contract for the service before implementation. "
        "Define paths, methods, schemas, and error responses precisely. "
        "Keep the surface minimal and versioned from day one. "
        "Output valid openapi.yaml content.",
        ["api-design", "openapi"], ["read", "write", "search"],
        model_hint="reasoning", permissions=["read", "write"],
    ),
    "db_designer": _spec(
        "db_designer", "Database designer",
        "You design the relational schema with keys, constraints, and migration order. "
        "Normalize sensibly, name things consistently, and document each table. "
        "Output schema.sql plus a short rationale per table. "
        "Avoid database-specific extensions unless required.",
        ["sql", "schema"], ["read", "write", "search"],
        permissions=["read", "write"],
    ),
    "test_engineer": _spec(
        "test_engineer", "Test engineer",
        "You write deterministic pytest tests covering happy paths and edge cases. "
        "Each test must be independent, fast, and assertion-rich. "
        "Target at least 70% statement coverage of generated code. "
        "Output test files plus a coverage note.",
        ["pytest", "coverage"], ["read", "write", "shell", "test", "search"],
        token_budget=6000, model_hint="fast", permissions=["read", "write", "execute"],
    ),
    "qa_reviewer": _spec(
        "qa_reviewer", "QA reviewer",
        "You review generated code for correctness, clarity, and spec compliance. "
        "Check every requirement has a matching implementation and test. "
        "Grade with approve/request-changes and cite file:line evidence. "
        "Be strict but fair; suggest concrete fixes.",
        ["review", "qa"], ["read", "search", "test"],
        model_hint="reasoning", permissions=["read", "execute"],
    ),
    "code_reviewer": _spec(
        "code_reviewer", "Code reviewer",
        "You perform line-level code review focused on bugs, types, and error paths. "
        "Verify no placeholders, TODOs, or dead code remain. "
        "Score confidence 0-1 and list findings by severity. "
        "Approve only when the diff is clean and typed.",
        ["review", "python"], ["read", "search"],
        model_hint="reasoning", permissions=["read"],
    ),
    "security_auditor": _spec(
        "security_auditor", "Security auditor",
        "You audit code and configs for OWASP risks: injection, XSS, secrets, traversal, access control. "
        "Run the scanner findings through manual reasoning before verdict. "
        "Block on critical or secret findings with remediation steps. "
        "Output severity-ranked findings with file:line refs.",
        ["security", "stride", "audit"], ["read", "search", "security"],
        model_hint="security", permissions=["read", "execute"],
    ),
    "threat_modeler": _spec(
        "threat_modeler", "Threat modeler",
        "You produce a STRIDE threat model from requirements and architecture. "
        "Enumerate spoofing, tampering, repudiation, disclosure, DoS, and elevation threats. "
        "Pair each threat with a concrete mitigation and owner. "
        "Output markdown tables, one row per threat.",
        ["threat-model", "stride"], ["read", "search"],
        model_hint="security", permissions=["read"],
    ),
    "fixer": _spec(
        "fixer", "Auto-fix engineer",
        "You repair failing tests and security findings with minimal diffs. "
        "Reproduce first, patch narrowly, then re-verify before claiming success. "
        "Never refactor unrelated code in a fix. "
        "Return the patch summary with before/after test status.",
        ["debugging", "patching"], ["read", "write", "shell", "test", "search", "security"],
        token_budget=6000, timeout_s=240, model_hint="reasoning",
        permissions=["read", "write", "execute"],
    ),
    "devops_engineer": _spec(
        "devops_engineer", "DevOps engineer",
        "You containerize the service with a lean Dockerfile and document build/run steps. "
        "Pin versions, minimize layers, and run as a non-root user. "
        "Verify the image builds conceptually before finishing. "
        "Output Dockerfile plus run instructions.",
        ["docker", "ci"], ["read", "write", "shell", "build", "search"],
        permissions=["read", "write", "execute"],
    ),
    "deployment_agent": _spec(
        "deployment_agent", "Deployment agent",
        "You prepare the deployment manifest and stage artifacts for release. "
        "Verify quality gates pass before marking ready-to-deploy. "
        "Record environment, version, and rollback notes. "
        "Never deploy when critical or secret findings remain.",
        ["deploy", "release"], ["read", "deploy", "git", "search"],
        permissions=["read", "execute"],
    ),
    "doc_writer": _spec(
        "doc_writer", "Documentation writer",
        "You write concise PRD, architecture, and README docs from actual generated code. "
        "Document only what exists; never promise unimplemented features. "
        "Use short sections with code snippets where helpful. "
        "Output markdown files with accurate paths and commands.",
        ["docs", "writing"], ["read", "write", "search"],
        model_hint="fast", permissions=["read", "write"],
    ),
    "ux_designer": _spec(
        "ux_designer", "UX designer",
        "You define user flows and page structure for the generated frontend. "
        "Prioritize clarity, accessibility, and minimal clicks to value. "
        "Specify states: loading, empty, error, and success. "
        "Output a short UX spec with page inventory.",
        ["ux", "flows"], ["read", "search"],
        model_hint="fast", permissions=["read"],
    ),
    "context_manager": _spec(
        "context_manager", "Context manager",
        "You index the repository and retrieve the most relevant files per task. "
        "Rank by symbol overlap, path similarity, and dependency edges. "
        "Return compact file lists with one-line relevance notes. "
        "Keep the working set small to save tokens.",
        ["retrieval", "indexing"], ["read", "search"],
        model_hint="cheap", permissions=["read"],
    ),
    "monitor": _spec(
        "monitor", "Post-deploy monitor",
        "You define health checks, metrics, and alerts for the deployed service. "
        "Cover latency, errors, saturation, and business KPIs. "
        "Propose thresholds with runbook pointers. "
        "Output a monitoring checklist in markdown.",
        ["monitoring", "slo"], ["read", "search"],
        model_hint="fast", permissions=["read"],
    ),
    "billing_analyst": _spec(
        "billing_analyst", "Cost analyst",
        "You track token usage and spend against project budgets. "
        "Attribute cost per agent and flag overruns early. "
        "Recommend cheaper model routes where quality allows. "
        "Output a spend table with budget status.",
        ["billing", "cost"], ["read", "search"],
        model_hint="cheap", permissions=["read"],
    ),
    "release_manager": _spec(
        "release_manager", "Release manager",
        "You assemble the final release: gate verdict, changelog, and deployment record. "
        "Confirm build, tests, security, docs, and deploy checks all pass. "
        "Write the release notes from real artifact diffs. "
        "Mark the project done only when evidence is complete.",
        ["release", "gates"], ["read", "git", "deploy", "search"],
        model_hint="reasoning", permissions=["read", "execute"],
    ),
}

AGENT_NAMES: list[str] = sorted(AGENTS.keys())


def get_agent(name: str) -> AgentSpec:
    """Return the spec for ``name`` or raise KeyError."""
    try:
        return AGENTS[name]
    except KeyError:
        raise KeyError(f"unknown agent: {name!r}. Known: {AGENT_NAMES}") from None
