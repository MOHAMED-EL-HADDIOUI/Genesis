# CHANGELOG
## v0.4.1 — 2026-09-07 (dogfood + precision)
- Ran Genesis debt engine on itself: fixed 3 detector precision bugs in `packages/prodops/debt.py` (method-def `exec()` false positive, own-vocabulary self-matches, comment mentions) → 0 secdebt + 0 vocab-arch findings on own codebase.
- `doctor`: fixed sys.path FAILs (queue/sandbox now PASS); `verify-all` cloud probe accepts `infrastructure/kubernetes/` (was WARN, now PASS).
- `tests/test_debt_precision.py`: 9 precision regression tests.
- `tests/test_migrations.py`: additive-only DDL enforcement + idempotent apply + backup/restore roundtrip.
- Frontend: v0.4 typed clients (runtime/secrets/cloud/trust/repos/prodops) + Production tab with SAFE/APPROVAL/BLOCKED badges; tsc clean, build green.
## v0.4.0 — 2026-09-07 (production autonomy, cloud runtime)
- ExecutionRuntime (`packages/runtime_exec` + `POST .../runtime/run`, `GET /runtime/status`): Local/Docker/K8s + auto-select + network policy + `runtime_runs` accounting. VERIFIED IN CONTAINER (nobody/RO-fs/net-none/quotas/no-leak) and k8s job Complete (runAsUser 65534 fix). 21 tests.
- SecretBroker (`packages/secrets` + safety grants API): Env/Vault/AWS/GCP/Azure providers, TTL injection, rotation, audit; leak-negatives green. Live providers SKIPPED (no creds).
- Cloud (`packages/cloud` + cloud API): AWS/Azure/GCP descriptors with ownership labels, plan→INFRASTRUCTURE_PLAN.md, estimator/guard/monitor, terraform gen + offline validation; apply/destroy fail closed (409) without creds. SKIPPED live.
- Trust (`packages/trust` + trust API): per-agent risk matrix, privileged-action gate, injection detector + trust levels + boundary; adversarial battery green.
- Repos (`packages/repos` + repos API): multi-repo sets, hosting interfaces (stub-proven), webhooks, review bot, triage, issue→PR (no auto-merge).
- ProdOps (`packages/prodops` + prodops API): SLOs, canary 10→25→50→100, risk score, migration analyzer, backup/restore-tested, releases + evidence, lifecycle, debt/health/drift, quality scores, quotas.
- CLI: `doctor` (fixed sys.path FAILs), `benchmark`, extended `verify-all` (16 areas + env matrix) → 16 PASS 2 WARN 0 FAIL live.
- Golden v040 23-step canonical scenario green (incl. rollback→incident→postmortem→release evidence).
- Frontend: v0.4 typed clients + Production tab (runtime/cloud/secrets/SLOs/debt/health + SAFE/APPROVAL/BLOCKED badges); tsc clean, vite build green.
- Docs: RUNTIME/DOCKER_SANDBOX/CLOUD/AWS/AZURE/GCP/SECRETS/PROMPT_INJECTION/AGENT_TRUST/INCIDENTS/SLO/DISASTER_RECOVERY/MULTI_REPO/RELEASES + V040_*.
- Suite: 275 collected, 273 passed, 2 skipped, 0 failed (chunked serial runs).
## v0.3.0 — 2026-09-06 (durable autonomy)
- Durable workflows (B1): TaskGraph/DependencyResolver levels, SQLite queue (claim/ack/nack/visibility timeout/DLQ/scheduled/per-agent+per-project limits), Engine create/start/resume/retry/cancel with checkpoints; restart = new Engine on same DB, no COMPLETED redo. 8 tests.
- Runtime+governance (B2): AgentRuntime (registry+prompt version+ModelRouter+validate+persist+eval), ToolGateway (policy→execute→tool_calls+audit), PolicyEngine + seeded defaults, approvals + production promotion gate, cost warn/block enforcement, prompt_versions. 11 tests.
- Workspace+repair+intel (B3): WorkspaceManager, hardened sandbox2, patch-first (hashes, size guard), FixLoop evidence-first (max 5 → BLOCKED), 15-class classifier, TestImpactAnalyzer, intel2 symbols/callers/imports, 7 fixtures. 24 tests.
- Security+knowledge (B4): vuln lifecycle (accepted/false_positive/suppressed + confidence/CVE/remediation), SBOM from AST imports, builds, secret redaction + SecretReference + ContextSanitizer, LLM output schemas, trace/ADRs/memory/timeline/incidents. 17 tests.
- CLI+export (B5): `apps/cli/genesis.py` (16 commands incl. `verify-all`) + `scripts/genesis.ps1`; `GET .../export?format=zip` + manifest. 12 tests.
- Golden/chaos/perf/metrics (B6a): end-to-end evidence chain incl. injected bug → fix → fail-closed canary; 6 chaos tests; bench.py; `GET /metrics/prom` (12 genesis_* series). 13 tests.
- Frontend autonomy UI (`apps/web/src/views/autonomy/`): WorkflowDag, Approvals, Policies, Incidents, Timeline, Costs, Evaluations, Workspace, Knowledge; typed clients for every v0.3 endpoint incl. export ZIP + manifest.
- Docs: WORKFLOW_ENGINE/AGENT_RUNTIME/TOOL_SECURITY/SANDBOX/REPOSITORY_ENGINE/POLICY_ENGINE/MODEL_ROUTING/MEMORY/CLI/OPERATIONS + V030_GAP_ANALYSIS + V030_IMPLEMENTATION_PLAN + docs/ADDENDUM_100 + DIAGRAMS durability section.
- Evidence: pytest 132 passed 0 failed; tsc clean; vite build green; `genesis verify-all` 13 PASS 1 WARN 0 FAIL.
## v0.2.0 — 2026-09-05 (100% push)
- OAuth login: GitHub + Google authorization-code flow (start/callback, HMAC state, account linking, 7 tests).
- Deployment strategies: rolling / blue-green / canary with traffic steps, health-gated promotion, auto-rollback (10 tests).
- Repo intelligence: predictive risk hotspots (AST complexity + coverage + size) and TF-IDF semantic code search (2 tests).
- Live LLM path: real HTTP provider adapters proven against a stub server; factory routes each agent through ModelRouter when keys are set, records actual model/usage (2 tests).
- Git API: project-scoped diff/log/commit with audit traceability (3 tests); factory auto-commits generated code.
- docs/DIAGRAMS.md (mermaid), docs/ADDENDUM_100.md, frontend client fns for all new endpoints.
- Suite: 47 passed, 0 failed. `scripts/validate.ps1`: VALIDATE OK.
## v0.1.0 — 2026-09-05
- tests/: defensive pytest suite (auth, projects, workflow, agents-22, security SAST, contract, e2e-lite) — green with or without backend.
- infrastructure/: Dockerfile.api/web, compose (api/web/worker), k8s deployment+service, terraform staging/prod vars, CI (py_compile+pytest+secret-scan+web build+container).
- scripts/: setup/dev/validate/demo (PS 5.1).
- docs: README/ARCHITECTURE/SECURITY/DEPLOYMENT/CONTRIBUTING/PRD/THREAT_MODEL/API/DESIGN_SYSTEM + .env.example.
- Backend/frontend implementation continues in parallel workers (apps/api, apps/web, packages/).
