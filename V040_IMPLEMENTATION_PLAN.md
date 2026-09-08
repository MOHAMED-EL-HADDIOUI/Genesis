# V040 Implementation Plan

## Shared contracts (all workers)

- Migration `apps/api/migrations/004_v04.sql` (landed first, additive only):
  repositories, repo_links, review_comments, webhooks, slos, releases,
  secret_grants, quotas, runtime_runs, canary_checks, backups, postmortems,
  approval_votes; ALTER approvals ADD quorum INTEGER DEFAULT 1;
  ALTER projects ADD lifecycle TEXT DEFAULT 'development'.
- Stdlib + fastapi + pydantic + jose only. Typed, no placeholders.
- Mutations → audit row + event. Tenant scoping + cross-tenant tests everywhere.
- Cleanup guarantee: containers/volumes/temp repos/processes removed in
  finally paths; tests assert no leaks (list before/after where daemon exists,
  else SKIP).
- Status labels: IMPLEMENTED / VERIFIED LOCALLY / VERIFIED IN CONTAINER /
  VERIFIED INTEGRATION / VERIFIED IN CLOUD / SKIPPED / BLOCKED / FAILED.
  Opt-in live tests skip cleanly without creds; never report skips as passes.
- Backward compat: 132 existing tests stay green; additive endpoints/fields only.

## Workstreams (parallel)

- **C1 runtime** (`packages/runtime_exec/` + `routers/runtime.py`): ExecutionRuntime
  ABC (run/image/files/limits/network/secrets → result+usage) + LocalRuntime
  (hardened: jail, env strip, output caps, group kill, quotas accounted) +
  DockerRuntime (non-root user, RO base fs, rw /work, --network none|custom,
  --cpus/--memory/--pids-limit, timeout, labels genesis-*, log caps, rm -f
  cleanup, usage from stats) + KubernetesRuntime (job manifest build + kubectl
  apply/wait/logs/delete; SKIPPED without cluster) + select_runtime() +
  NetworkPolicy (disabled|allowlist|unrestricted, default disabled) enforced at
  gateway. Tests: matrix LOCAL PASS (+DOCKER PASS live here: build+run+limits+
  net-off proven; leak check), K8s SKIPPED honestly.
- **C2 secrets** (`packages/secrets/` + `routers/secrets.py`): SecretBroker
  (lookup/authorize/inject-short-lived/redact/rotate/audit/expire) + providers
  Env/Vault(stub-HTTP interface, opt-in live)/AWS/GCP/Azure (SDK-free HTTPS
  shape, opt-in live, offline capability+redaction tests) + inject into runtime
  envs only when policy allows + rotation job + audit trail. Tests incl.
  leak-negatives (LLM context/events/logs/artifacts clean).
- **C3 cloud** (`packages/cloud/` + `routers/cloud.py`): CloudProvider ABC +
  Compute/Database/Container/Storage/Secret/Network/Monitoring facets +
  capability registries + AWS/Azure/GCP implementations (plan/apply/verify/
  rollback shapes; apply requires creds → integration SKIPPED offline) +
  plan engine (ARCH→INFRASTRUCTURE_PLAN.md: resources/deps/regions/net/IAM/cost/
  risks/rollback) + CostEstimator/BudgetGuard/CostMonitor + Terraform generator
  (modules/envs/vars/outputs/backend; fmt/validate/plan when binary present else
  offline checks) + policy validation of plan. Tests: plan determinism, cost
  math, terraform text valid, guard blocks over-budget, provider caps registry.
- **C4 llm+trust** (`packages/llm/health.py, routing_v3.py`; `packages/trust/`:
  model.py, injection.py): health ledger + capability registry + v3 router +
  4-level recovery (timeout/429/5xx/invalid/context-overflow/partial/tool-fail;
  security ops pinned, policy-forbiddable fallback) + trust matrix per agent
  (risk/permissions/tools/models/envs/networks) + privileged-action gate +
  PromptInjectionDetector/ContextTrustClassifier/InstructionBoundary (7 content
  sources) + trust-level enforcement (never downgrade). Tests incl. adversarial
  payload battery (IGNORE INSTRUCTIONS…), downgrade refusal, recovery chain.
- **C5 repos** (`packages/repos/` + `routers/repos.py`): RepositorySet/Graph/
  CrossRepoChangePlan, monorepo/polyrepo/hybrid detect, GitHub/GitLab/Bitbucket
  behind common interface (urllib; opt-in live else stub-tested), webhooks
  receiver (push/PR/issue/release/deployment → pipeline run + posted findings),
  review bot (diff→impact→tests→security→arch→file:line comments), issue→fix→PR
  (no auto-merge w/o policy), triage classifier (8 classes + priority/severity/
  complexity/components/agent). Tests with stub hosting server.
- **C6 prodops** (`packages/prodops/` + `routers/prodops.py` + lifecycle tables):
  SLO CRUD + gate, canary intelligence (10→25→50→100 measure/compare/abort on
  error/latency/health/resource), deploy risk score, migration safety analyzer
  (DROP/destructive ALTER/type/blocking detect), backup→restore-test→report,
  OTel/Prometheus trace correlation IDs, agent quality score + regression bench
  store, golden benchmark projects manifest, eval scorecard → GENESIS_EVAL_REPORT,
  release engine (semver/changelog/artifacts/SBOM/tag/evidence), lifecycle
  transitions → retirement, debt engine, health index trends, doc-drift detect,
  change intelligence per deploy, postmortem gen, autonomous rollback gate
  (policy+confidence+verified degradation+known target), quotas enforce. Tests.
- **C7 surface+proof** (CLI doctor/verify-all-16 areas/benchmark/eval/security
  commands + `genesis doctor`; tests/e2e/golden_v040/ 23-step scenario incl.
  Docker-sandbox stages + health-degradation→rollback→incident→postmortem→release
  evidence; adversarial suite §53/§54; DR tests §55/56 incl. real restore;
  env-matrix reporter; perf §80 report; frontend Cloud/Secrets/SLO/Runtime/
  Quality/Repos + autonomy-boundary badges; 14 docs §82; final report §85).
