# V030 Gap Analysis (evidence from inspection, 2026-09-05)

How verified: listed `packages/*`, `tests/*.py`, `routers/*.py`; grepped
`orchestration/queue.py`, `sandbox/runner.py`, `tools/base.py`.

## Existing (keep, do not rewrite)

- v0.2.0 API: auth+JWT+RBAC+API keys, OAuth start/callback (github/google),
  projects + state machine, run→factory pipeline, artifacts/files versioning,
  test_runs, security_scans, deployments + rolling/blue-green/canary + rollback,
  git diff/log/commit, risk hotspots, TF-IDF search, events/SSE, metrics.
- `packages/llm`: real urllib adapters + ModelRouter w/ fallback + local engine.
- `packages/agents/registry.py`: 22 agents with instructions/tools/budgets.
- `genesis_api/factory.py`: 11-phase loop wired to API schema (47 tests green).
- Frontend: typed clients, control-center views, tsc+vite green.

## Missing (v0.3 must build)

- Durable workflows: `orchestration/queue.py` is **in-memory only** (Task dataclass,
  statuses queued|running|done|failed|dlq|cancelled) — restart loses everything.
  No workflow_id/task lineage/checkpoint columns anywhere in DB.
- DAG execution: no TaskGraph/DependencyResolver/Scheduler/WorkerPool; factory runs
  phases strictly sequentially.
- Queue abstraction: no visibility timeout, ack, scheduled execution, per-agent or
  per-project concurrency limits, no backend interface for Redis/NATS/etc.
- Unified AgentRuntime: agents execute via ad-hoc `runner.py` + factory code, no
  common load-context→permissions→execute→validate→persist→emit path; agents could
  bypass it (nothing to bypass *through*).
- Registry versioning: no agent versions, no prompt versions recorded on runs.
- ToolGateway: `tools/base.py` has allowlist `check_permission` + ToolLogger only —
  no policy engine, no central audit record with agent/project/workflow/task/args/
  duration/status.
- WorkspaceManager: none. Factory writes `generated_projects/<id>/` relative to CWD
  (location depends on launch dir — root vs apps/api inconsistency observed).
- Traceability: `knowledge_edges` table exists but nothing writes REQ→…→TEST links.
- ADRs: none generated. Memory v2: none (only `decisions`). Approvals: only a
  free-form `decisions` insert on approve. Policies: YAML example in docs only.
- Incidents: none. Timeline: audit_logs exist but no unified immutable view.
- SBOM/builds: none. Export: none. CLI: none (`scripts/*.ps1` only).
- Vuln lifecycle: issues have status open(+fixed?) but no accepted/false_positive/
  suppressed, no confidence/evidence/CVE/remediation fields.
- Cost enforcement: budgets table + ledger exist, no soft/hard limit evaluation.
- ContextSanitizer / SecretReference resolution: secrets_refs table exists, unused
  by agents/LLM path. LLM output schemas: none (free-form template strings).
- Metrics: JSON summary endpoint only, no `genesis_*` series.
- Fixtures dir, golden E2E, chaos tests, benchmarks: absent.

## Broken / tech debt

- Factory `generated_projects` path is CWD-relative (root vs apps/api drift).
- `packages/orchestration/pipeline.py` targets a legacy demo schema diverging from
  the API schema (kept only for smoke test; factory.py is canonical — candidate
  for deprecation note, not deletion per backward-compat rule).
- `list_deployments` omits new strategy columns (deploys router returns full rows;
  minor inconsistency).

## Needs hardening

- Sandbox (`sandbox/runner.py` docstring: "Not a security boundary") — timeout +
  env-strip + tempdir only. v0.3: structured workspace layout, output caps,
  no-network attempt, process-group kill, Windows ACL note; honest limits in docs.
- Secret leak surface: idea text lands in PRD.md; passwords must never reach
  audit/events/issues — needs automated tests + redaction.
- Tenant isolation: covered for projects/git/deploys; new tables/endpoints must
  extend the same tests.
- Migrations: 001→002 applied cleanly; 003 must stay additive + migration-tested.

## Needs integration

- New engines (workflow, runtime, gateway, workspace, fix-loop, intel-v2,
  security-v2, policy, incidents) must converge in ONE golden E2E proving the
  §60 20-step scenario, plus `genesis verify-all` summarizing all areas.
