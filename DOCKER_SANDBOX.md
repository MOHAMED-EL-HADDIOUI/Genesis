# Docker Sandbox (v0.4)

`packages/runtime_exec/docker.py` implements the §3 sandbox: non-root (`-u
nobody`), read-only base fs, ephemeral rw `/work`, `--network none` default,
`--cpus/--memory/--pids-limit`, `--stop-timeout 10`, `genesis-run=<id>` labels,
log caps, `rm -f` in finally + `cleanup_orphans()` label sweep.

Verified live (`tests/test_runtime.py`): runs as UID 65535 (nobody), write
outside /work blocked by read-only fs, egress blocked with `--network none`,
no container leaks (before/after label listing). Allowlist mode fails closed
until a pre-created network is wired. K8s equivalent: `k8s.py` manifest
(runAsNonRoot + runAsUser 65534, readOnlyRootFilesystem, resources, TTL).

Limits: image must exist locally or be pullable; Docker Desktop on Windows
runs Linux containers (Windows-container mode untested → BLOCKED if detected).
