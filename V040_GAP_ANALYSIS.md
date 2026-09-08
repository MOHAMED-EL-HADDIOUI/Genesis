# V040 Gap Analysis — status taxonomy per §76

Levels: IMPLEMENTED (code exists) / VERIFIED LOCALLY (test evidence here) /
VERIFIED IN CONTAINER / VERIFIED INTEGRATION / VERIFIED IN CLOUD / SKIPPED.

Machine truth (probed 2026-09-06): Docker daemon LIVE (containers running),
git 2.46 LIVE, kubectl client only (no cluster → K8s SKIPPED unless a context
appears), network reachable, NO cloud credentials, NO GitHub token, NO LLM keys.

## Implemented + verified locally (v0.3, keep)

durable workflows + DAG + queue + checkpoints, runtime/registry/prompts/gateway,
policy engine, approvals, workspace, sandbox2 (timeout/env-strip/kill),
patch-first, fix loop, classifier, impact analyzer, intel v1/v2, security v2,
SBOM, redaction, SecretReference (store-only), ContextSanitizer, LLM schemas,
trace/ADR/memory/timeline, incidents, OAuth flows, strategies, risk, search,
ModelRouter+fallback, CLI (16 cmds), export ZIP, golden E2E, chaos, bench,
metrics/prom, 132 tests green.

## Partial / local-only (v0.4 must upgrade)

- Sandbox: timeout/env/kill only — no fs read-only, no user ns, no CPU/mem/PID
  quotas, no network policy. → ExecutionRuntime (Local hardens what Windows
  allows; Docker enforces the rest when daemon reachable).
- SecretBroker: only store+never-return refs. Missing: short-lived injection
  into execution envs, rotation, expiry, Vault/AWS/GCP/Azure providers.
- Cloud: interfaces sketched in docs only; zero provider code.
- Terraform: static stub file; no generation/validate/plan/policy pipeline.
- LLM: adapters + v2 routing proven via stubs only; no health tracking, no
  history-aware routing, no downgrade prohibition for security ops.
- Trust: agent permissions exist (allowlist) but no risk_level/model/env/net
  matrix, no privileged-action gate beyond approvals/prod-deploy.
- Prompt injection: no detector; repo content flows into prompts unclassified.
- Repos: single generated dir; no RepositorySet, no hosting APIs, no webhooks,
  no review bot, no issue→PR loop, no triage.
- Incidents: open/event/resolve only; no SLOs, no smart canary (fixed 10/50/100),
  no risk score, no migration analyzer, no backup/restore, no postmortem doc,
  no tracing correlation, no quality score, no releases/evidence, no lifecycle
  past deployment, no debt/health/drift/change intelligence.
- Policy: org-level flat rules; need org→project→env→agent→workflow→tool→deploy
  composition + multi-approver/quorum/time-limited approvals.
- Quotas: budgets (USD) only; no CPU/mem/disk/time/concurrency quotas.
- Frontend: no Cloud/Secrets/SLO/Runtime/Quality/Repos views; autonomy boundary
  (SAFE / REQUIRES APPROVAL / BLOCKED) not visualized.
- CLI: no runtime/sandbox/cloud/incident/policy/eval/benchmark/doctor commands.
- verify-all: 14 areas, no SKIPPED state, no Docker/Cloud/Incident/Recovery areas.
- Golden v040 (23-step, §77) and cloud golden (§78) do not exist; cleanup
  guarantee untested; no adversarial suite; no DR tests.

## Honest SKIPPED column (environment-bound, opt-in tested)

Real GitHub/GitLab/Bitbucket calls, cloud provisioning, live LLM providers,
K8s execution — interfaces + stub/opt-in tests; SKIPPED without credentials,
never reported as passed (§51/§52).
