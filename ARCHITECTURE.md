# ARCHITECTURE (adapted from SYSTEM_ARCHITECTURE.md — source of truth)

## Runtime
FastAPI 3.12 + SQLite WAL (portable to Postgres via `DATABASE_URL`); Vite React TS;
in-process BackgroundTasks + DB job table (Redis/Kafka-swappable); deterministic
template LLM engine by default with OpenAI/Anthropic/Google/Local adapters behind
`LLMProvider`+`ModelRouter`; temp-dir subprocess sandbox; pbkdf2+HMAC auth + org RBAC.

## Module inventory
| Path | Responsibility | Status |
|---|---|---|
| apps/api/genesis_api | main, config, db+migrations, routers, services | backend worker |
| apps/web/src | dashboard, workflow viz, SSE client, tokens.css | frontend worker |
| apps/worker | orchestrator loop entrypoint | backend worker |
| packages/agents | 22 agent defs (see tests/test_agents.py) | backend worker |
| packages/orchestration | state machine, queue, executor, DLQ, events | backend worker |
| packages/llm | providers, router, token/cost ledger | backend worker |
| packages/tools | File/Git/Shell/Search/Test/Build/Security/Deploy (permission-gated) | backend worker |
| packages/security | SAST regex, secret scan, dep audit, threat model | backend worker (+tests/test_security.py mirrors rules) |
| packages/testing | quality gates, pytest wrapper | backend worker |
| packages/sandbox | isolated exec | backend worker |
| packages/observability | metrics, audit log, billing | backend worker |
| packages/context | repo index, dep graph, knowledge graph | backend worker |
| packages/shared | schemas, errors `{error:{code}}`, config, event bus | backend worker |
| packages/git | CLI-backed traceable commits | backend worker |
| tests/ | 7 pytest modules (this shipment) | DONE |
| infrastructure/ | docker, compose, k8s, terraform | DONE |
| scripts/ | setup/dev/validate/demo ps1 | DONE |

## State machine
CREATED->DISCOVERY->REQUIREMENTS->ARCHITECTURE->DATABASE->API->IMPLEMENTATION->
TESTING->REVIEW->SECURITY->VALIDATION->DEPLOYMENT->MONITORING->COMPLETED,
plus FAILED/PAUSED/CANCELLED. Every transition emits event + audit log.
Tests: tests/test_projects.py (local sequence asserts) + test_workflow.py.

## Events (SSE)
project.created, agent.started/progress/completed, artifact.created,
test.started/failed, bug.detected, patch.created, security.issue,
deployment.started/completed.

## v0.3 — Autonomous Software Factory (appended 2026-09-06)

Module inventory additions (all additive; no v0.2 route modified):

| Path | Responsibility | HTTP surface |
|---|---|---|
| packages/workflow/{engine,graph,queue}.py | durable task-DAGs (`WorkflowEngine.create/get/start/retry_task/cancel`, `TaskGraph.levels`) | routers/workflows.py: `POST/GET /{id}/workflows`, `GET .../{wid}`, `POST .../start\|retry\|cancel` |
| packages/runtime/{runtime,registry,prompts}.py + policy.py/budget.py/gateway.py | agent loop, `PolicyEngine`, `check_budget` → `{spent,limit,pct,state}` | routers/governance.py: org policies CRUD, approvals request/decide, evals, budget, promote (prod needs approved approval, else 202) |
| packages/workspace/{manager,fixloop,impact,intel2,classify,patch,sandbox2}.py | isolated workspaces, `FixLoop.repair`, `TestImpactAnalyzer`, symbol intel | routers/workspace.py: workspace create/get/run, repair, impact, intel2/{symbols,callers,breaks} |
| packages/knowledge/{timeline,trace,adr,memory,incidents}.py | timeline union, trace graph, ADRs, scoped memory (`VALID_SCOPES`), incidents | routers/knowledge.py: timeline, trace, adrs(+seed/markdown), sbom, builds, memory, vulns(+status), incidents(+resolve/from-deployment) |
| packages/security/{redact,sbom,vuln}.py | `SECRET_PATTERNS` redaction, `build_sbom`, vuln lifecycle (`VALID_STATUSES`) | routers/safety.py: `GET /org/redaction-check`, secrets refs; knowledge router: sbom/vulns |
| packages/llm/{router,providers,ledger,sanitize,schemas}.py | `ModelRouter`, OpenAI/Anthropic/Google/Local adapters, usage ledger, `ContextSanitizer` | surfaced via budget/evals endpoints |
| apps/web/src/views/autonomy/*.tsx | WorkflowDag, Approvals, Policies, Incidents, Timeline, Costs, Evaluations, Workspace, Knowledge | typed clients in apps/web/src/api.ts (v0.3 section); ProjectDetail tabs + global Policies nav |

Details: WORKFLOW_ENGINE.md, AGENT_RUNTIME.md, TOOL_SECURITY.md, SANDBOX.md,
REPOSITORY_ENGINE.md, POLICY_ENGINE.md, MODEL_ROUTING.md, MEMORY.md, CLI.md, OPERATIONS.md.
Explicitly out of this cut (no backend route): project export manifest/ZIP and a
Prometheus-text scrape — the frontend ships best-effort clients (`getExportManifest`,
`downloadExportZip`, `getPromText`) that degrade gracefully.
