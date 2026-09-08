# V040 Architecture (delta on top of v0.3)

```
Agent → ToolGateway → PolicyEngine → ExecutionRuntime → Isolated Env
       (trust lvl)    (composable)    ├─ LocalRuntime   (hardened proc)
                                      ├─ DockerRuntime  (non-root, RO fs, quotas, netpolicy)
                                      └─ KubernetesRuntime (job, SKIPPED w/o cluster)
```

- Runtime selection: `select_runtime()` probes K8s context → Docker daemon →
  Local; every run records runtime + limits in `runtime_runs` (accounting).
- Secrets: `SecretBroker` fronts Env/Vault/AWS/GCP/Azure providers; values enter
  execution envs only (short-lived), never LLM context/events/logs (redaction
  enforced + tested).
- Cloud: `CloudProvider` ABC (compute/database/container/storage/secret/network/
  monitoring) × AWS/Azure/GCP; all mutations go plan → cost → policy → approval →
  apply → verify → rollback. Terraform generated (modules/envs/vars/outputs),
  `fmt/validate/plan` gates where binaries exist, else offline HCL sanity + SKIP.
- LLM: health ledger (availability/latency/cost/failures) + v3 routing
  (task/complexity/sensitivity/repo-size/context/cost/latency/health/history);
  4-level fallback; security ops pinned (no silent downgrade, policy can forbid).
- Zero-trust: trust levels SYSTEM>POLICY>USER>TRUSTED_META>CODE>EXTERNAL>UNTRUSTED;
  injection detector scans repo content before it enters prompts; privileged
  actions (prod deploy, cloud create, secret access, migration, IAM, netconfig,
  sec-exception, self-mod) require policy authorization + approvals (quorum).
- Repos: RepositorySet graph over providers (GitHub/GitLab/Bitbucket/local) behind
  one interface; webhooks → analyze → test → scan → review → post findings;
  issue → interpret → implement → PR (merge only with policy permit).
- Prod ops: SLOs gate promotion; canary 10→25→50→100 with measure/compare/abort;
  risk score gates approval strength; migration analyzer blocks destructive ops;
  backup→restore-test→report; release = versioned evidence package (commit, build,
  tests, security, SBOM, hashes, deploy, health, approval, rollback state).
- Status honesty: every check reports IMPLEMENTED/LOCAL/CONTAINER/INTEGRATION/
  CLOUD/SKIPPED/BLOCKED/FAILED; env matrix LOCAL/CI/DOCKER/CLOUD in verify-all
  and doctor (PASS/WARN/FAIL/SKIPPED + remediation).
```

See V040_IMPLEMENTATION_PLAN.md for workstreams C1–C7 and migration 004.
