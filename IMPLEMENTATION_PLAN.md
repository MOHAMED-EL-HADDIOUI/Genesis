# Genesis — Implementation Plan (incremental, testable)

## Commands
```
Backend dev:  uvicorn genesis_api.main:app --reload --port 8000        (from apps/api)
Backend test: python -m pytest -q                                      (from apps/api, also tests/ at root)
Frontend dev: npm install; npm run dev                                 (from apps/web)
Frontend build: npm run build
Full validate: scripts/validate.ps1  (migrations + api boot + pytest + web build)
```

## Structure
```
apps/api/genesis_api/   FastAPI app (main, config, db, routers, services)
packages/*/             real library code (api adds root to sys.path)
apps/web/src/           React control center
tests/                  pytest (imports apps/api)
scripts/                setup/dev/validate/demo
```

## Style
- Python: typed, pydantic v2 schemas at boundaries, structlog-style JSON logs, no `eval`, parameterized SQL only, small modules.
- TS: strict, functional components, container/presentation split, design tokens in `tokens.css`.

## Testing strategy
- pytest: unit (orchestrator, state machine, router, tools perms) + integration (auth->project->run->artifacts->tests->security->deploy) + contract (OpenAPI matches impl) + security (secret scan, authz).
- Frontend: `tsc --noEmit` + `vite build` as gate.
- Coverage target 70 MVP; gates enforce build/tests/security, 0 critical, 0 secrets.

## Boundaries
- Always: run tests before done; validate input at boundaries; audit-log mutations; version artifacts.
- Ask first: schema changes, new deps, CI changes.
- Never: commit secrets; run generated code on host unsandboxed; prod deploy without approval; fake test reports.

## Milestones (each: implement -> test -> review -> fix -> retest)
1. **M1 Foundation**: config, db+migrations, auth+RBAC, projects+state machine, events/audit, health/metrics. Verify: pytest auth+project, APIs respond.
2. **M2 LLM+Agents+Tools**: providers/router/ledger, 22 agent defs, permission-gated tools, sandbox. Verify: unit tests.
3. **M3 Orchestrator loop**: queue/executor/DLQ/retries, Generate->Test->Review->Security->Fix->Validate pipeline producing real artifacts + example project that runs. Verify: integration run test.
4. **M4 API surface + frontend**: all routers, SSE stream, dashboard views, workflow viz. Verify: contract test + web build.
5. **M5 Hardening+ship**: security scans, threat model, docker/compose, CI, k8s/terraform stubs, docs (README/ARCH/SECURITY/DEPLOYMENT/CONTRIBUTING/PRD/THREAT_MODEL/CHANGELOG), demo scenario, validate.ps1 green.

## Success criteria (DoD)
Builds; migrations succeed; backend+frontend start; APIs respond; auth works; idea->requirements->arch->repo->backend->frontend->tests->fix->security->review->build->deploy(local) works; agents execute; tests execute; failures detected + auto-fix attempted; scans+review execute; git traceability; artifacts versioned; audit events; deploy pipeline + health checks; docs exist.
