# Genesis — System Architecture

## 1. Objective
Genesis is an autonomous AI Software Factory: IDEA -> PRD -> Architecture -> Build -> Test -> Review -> Security -> Fix -> Validate -> Deploy -> Monitor. This doc is the build-time source of truth.

## 2. Runtime stack (chosen, with reasons)
- **Backend: FastAPI (Python 3.12) + SQLite (WAL)** — zero-ops local run, transactions, migrations as versioned SQL; Postgres-compatible schema (portable to Postgres via `DATABASE_URL`).
- **Frontend: Vite + React + TypeScript** — light, builds on Node 24, dark control-center UI, SSE for live events (no WS infra needed).
- **Worker: in-process BackgroundTasks + durable DB job table** — no Redis required for MVP; queue interface swappable to Redis/Kafka.
- **LLM abstraction: `LLMProvider` + `ModelRouter`** — OpenAI/Anthropic/Google/Local adapters; local deterministic template engine is default so the factory works offline; router picks reasoning vs cheap vs fast models, with fallback + budget caps.
- **Sandbox: temp-dir + subprocess(timeout, env-strip, resource best-effort)** — disposable execution before deploy.
- **Auth: pbkdf2_hmac + HMAC-signed token (std-only) / python-jose JWT** — email/password + org RBAC (owner/admin/developer/reviewer/viewer) + API keys.

## 3. Monorepo layout
```
apps/api/            FastAPI service (imports packages/*)
apps/web/            Vite React dashboard
apps/worker/         worker entrypoint (runs same orchestrator loop)
packages/agents/     22 agent definitions (instructions, schemas, budgets)
packages/orchestration/  state machine, task queue, executor, DLQ, events
packages/llm/        providers + router + token/cost ledger
packages/tools/      File/Git/Shell/Search/Test/Build/Security/Deploy tools (permission-gated)
packages/security/   SAST regex rules, secret scan, dep audit, threat model gen
packages/testing/    quality gates, pytest runner wrapper
packages/sandbox/    isolated exec
packages/observability/ metrics, audit log, billing
packages/context/    repo index (AST-lite), dependency graph, knowledge graph
packages/shared/     schemas, errors, config, event bus
packages/git/        git integration (CLI-backed, traceable commits)
infrastructure/docker|kubernetes|terraform
tests/               pytest suite (unit+integration+contract+e2e-lite+security)
scripts/             setup, dev, validate, demo
```

## 4. Core domain flows
- **Project state machine:** CREATED->DISCOVERY->REQUIREMENTS->ARCHITECTURE->DATABASE->API->IMPLEMENTATION->TESTING->REVIEW->SECURITY->VALIDATION->DEPLOYMENT->MONITORING->COMPLETED, with FAILED/PAUSED/CANCELLED. Deterministic transitions, every transition emits event + audit log.
- **Orchestrator loop:** Workflow -> TaskQueue (priority, deps, timeout, retries, DLQ, cancel) -> AgentExecutor (permission-checked ToolExecution) -> ArtifactStore (versioned) -> Validation (quality gates) -> next agent. Failure triggers BugHunter -> FixEngine -> re-test -> Review -> Security.
- **Quality gates (configurable):** build required, tests required, security required, coverage>=70 (MVP), 0 critical vulns, 0 leaked secrets, docs generated, deploy health-checked.
- **Events:** project.created, agent.started/progress/completed, artifact.created, test.started/failed, bug.detected, patch.created, security.issue, deployment.started/completed — via SSE `GET /api/v1/stream?project_id=`.
- **Multi-tenancy:** org_id on every row; all queries scoped; cross-tenant access = 403 + audit.
- **Billing:** token/model/duration ledger per project/org/agent; budgets pause workflows on exceed.
- **Knowledge:** Requirement->Feature->API->Service->File->Test->Finding edges stored in `knowledge_edges`; context manager returns only relevant files/symbols/decisions per agent (no full-repo dumps).

## 5. API (v1, versioned)
- `POST /api/v1/auth/register|login|keys` `GET /api/v1/auth/me`
- `POST/GET /api/v1/projects` `GET /api/v1/projects/:id` `POST /:id/run|pause|cancel|approve|retry|rollback`
- `GET /:id/workflow /:id/agents /:id/artifacts /:id/issues /:id/tests /:id/security /:id/deployments /:id/files /:id/metrics /:id/decisions`
- `GET /api/v1/stream` (SSE), `GET /api/v1/metrics`, `GET /health`, `GET /ready`
- Errors: `{error:{code,message,details}}` with 400/401/403/404/409/422/500 mapping. Pagination `{data,pagination}`. PATCH partial.

## 6. Security of Genesis itself
Zero-trust between agents: least-privilege tool permissions per agent (yaml), secret isolation (env-only, `.env` never committed), sandbox for generated code, audit log on every mutation, rate limits on auth, security headers, CORS allowlist. No auto prod deploy without approval policy.

## 7. Phases
P1 Foundation (auth, DB, projects, LLM, agents, workflow, dashboard, git). P2 Factory MVP (req/arch/db/backend/frontend/test/review/security agents). P3 Autonomous loop (fix/validate). P4 Deploy (docker/CI/staging/prod/rollback/observability). P5 Intelligence (repo intel, KG, context engine, routing, memory, cost opt).
