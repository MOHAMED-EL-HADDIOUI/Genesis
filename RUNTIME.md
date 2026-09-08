# Runtime (v0.4)

Pluggable execution: `packages/runtime_exec/` — `base.py` (ExecutionRuntime ABC,
RunSpec/RunResult, UnavailableError, record_runtime_run), `local.py`
(LocalRuntime: jail, env blocklist-strip, output caps, group kill),
`docker.py` (DockerRuntime: nobody, read-only fs, rw /work, net none, quotas,
labels, rm -f), `k8s.py` (Job manifest + kubectl lifecycle), `selector.py`
(auto k8s→docker→local), `netpolicy.py` (disabled|allowlist|unrestricted,
fail-closed).

API: `GET /api/v1/runtime/status`, `POST /api/v1/projects/:id/runtime/run`
(120s cap, audited, persisted to `runtime_runs`). Tests: `tests/test_runtime.py`
(20 passed, 1 skipped — live Docker + live K8s verified on this box on
2026-09-06; K8s needed `runAsUser: 65534` fix for runAsNonRoot images).

Status: Local VERIFIED LOCALLY · Docker VERIFIED IN CONTAINER · K8s VERIFIED
INTEGRATION (Docker Desktop cluster) · remote clusters SKIPPED (no context).
