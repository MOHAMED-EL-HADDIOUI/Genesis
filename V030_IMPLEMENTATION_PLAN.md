# V030 Implementation Plan

## Shared contracts (all workers MUST follow)

- **Migration `apps/api/migrations/003_v03.sql`** (authored first, additive only):
  new tables `wf_workflows`, `wf_tasks`, `tool_calls`, `approvals`, `policies`,
  `incidents`, `incident_events`, `trace_links`, `adrs`, `agent_evals`,
  `prompt_versions` (global), `memory_entries`, `sboms`, `builds`;
  new nullable/defaulted columns only: `issues.confidence/evidence/cve/remediation`,
  `agent_runs.prompt_version`. PKs TEXT (`dbmod.gen_id()`), `org_id` on every
  tenant row, `created_at/updated_at` ISO. Indexes on (org_id), (project_id),
  (workflow_id), (status).
- Python: stdlib + fastapi + pydantic + jose only. Typed, no TODOs/placeholders.
- Every state mutation: audit row + event emission (new event names in §42 list).
- Tenant scoping on every endpoint; cross-tenant tests for every new surface.
- Backward compat: all 47 existing tests keep passing; no breaking response changes
  (only additive fields/endpoints).

## Workstreams (parallel after migration lands)

- **B1 durable workflow** (`packages/workflow/`: graph.py, queue.py, engine.py;
  `routers/workflows.py`): TaskGraph+DependencyResolver (topo levels, cycle error),
  QueueBackend ABC + SqliteBackend (claim with BEGIN IMMEDIATE, visibility timeout,
  ack/nack, retries→DLQ, scheduled not-before, per-agent/per-project limits),
  Engine.create/resume/retry/cancel with checkpoint persist; states from spec §2.
  Survives "restart" = new Engine instance on same DB file. Tests: resume, retry,
  DLQ, parallel levels, cycle detection, crash-recovery simulation.
- **B2 runtime+governance** (`packages/runtime/`: runtime.py, registry.py, gateway.py,
  policy.py, prompts.py; extend `routers/` with approvals+policies 때): AgentRuntime
  (load agent version/instructions/context/memory/model/tools → permission enforce →
  execute via registry runner → validate output schema → persist agent_run with
  prompt_version → eval row → events), ToolGateway (policy check → execute →
  tool_calls row → audit), PolicyEngine (seed defaults: block_on_critical,
  production approval, max files, shell-in-prod deny; `policies` CRUD + evaluate()),
  approvals CRUD + approve/reject, production promotion gate wired into deploys
  (APPROVAL_REQUIRED status), cost enforcer (warn 80 / block 100, pause run),
  prompt_versions seed 1.0/agent. Tests for each.
- **B3 workspace+repair+intel** (`packages/workspace/`: manager.py, sandbox2.py,
  patch.py, fixloop.py, classify.py, impact.py, intel2.py; `fixtures/…` ×7):
  WorkspaceManager (create/dispose, write files, run pytest in sandbox layout
  source/build/test/artifacts/logs, diff, commit, rollback via git or snapshot),
  hardened sandbox runner (timeout, output caps, env strip, process-group kill,
  no-network best effort + documented Windows limits), Patch (unified diff,
  before/after hashes, size guard → approval), FixLoop (classify 15 classes →
  route agent → evidence bundle → patch → targeted tests (TestImpactAnalyzer) →
  regression → sec scan → review → accept/BLOCKED after max_attempts=5),
  intel v2 (symbols/callers/imports/test-map/API-map over workspace + impact set).
  Fixtures: simple-rest-api, saas-app, ai-app, buggy-project, vulnerable-project,
  failing-deployment, monorepo (each runnable pytest, tiny). Tests incl. real
  break→detect→fix→retest on buggy-project.
- **B4 security+knowledge** (`packages/security/`: vuln.py, sbom.py, supply.py,
  redact.py; `packages/knowledge/`: trace.py, adr.py, memory.py, timeline.py;
  extend routers): unified vuln model (open/accepted/fixed/false_positive/
  suppressed + confidence/evidence/CVE/remediation) + status transitions,
  SBOM from AST imports + builds records + `GET .../sbom`, secret redaction
  enforced on events/audit/issues + SecretReference resolve + ContextSanitizer
  (classify/redact/minimize/log) + LLM output schemas (ArchitecturePlan, PatchPlan,
  TestPlan, DeploymentPlan + validate_or_retry), trace links seed in factory flow
  + `GET .../trace`, ADRs auto-written + `GET .../adrs`, memory write/read,
  timeline union endpoint, incidents + post-deploy monitor hook (failed health →
  incident + rollback), tenant-isolation + secret-leak test suites.

## Integration (after B1–B4 green)

- B5: CLI `apps/cli/genesis.py` (init/create/run/status/workflow/agents/test/
  security/review/deploy/rollback/logs/validate/verify-all) over urllib + export
  endpoints (ZIP via shutil) + `genesis verify-all` PASS/WARN/FAIL summary.
- B6: golden E2E (§52 + §60 20 steps incl. injected bug + restart-resume proof),
  chaos suite (§53), perf benchmarks script, `genesis_*` metrics endpoint,
  frontend clients + Autonomy views, 12 docs (§56), final full validation.
