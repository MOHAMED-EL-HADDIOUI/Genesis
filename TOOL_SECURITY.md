# Tool Security (v0.3)

Permission-gated tool execution for agents.

## Code

| Path | Symbol | Role |
|---|---|---|
| `packages/tools/base.py` | `Tool` (ABC), `ToolResult`, `ToolLogger`, `PermissionError` | base contract; least-privilege grants per agent |
| `packages/tools/filetool.py` | file tool | scoped file read/write |
| `packages/tools/gittool.py` | git tool | repo operations via `packages/git/integration.py` |
| `packages/tools/shelltool.py` | shell tool | shell-outs (sandboxed, timeouts) |
| `packages/tools/searchtool.py` | search tool | code search |
| `packages/tools/testtool.py` | test tool | pytest runs |
| `packages/tools/buildtool.py` | build tool | builds |
| `packages/tools/securitytool.py` | security tool | scans |
| `packages/tools/deploytool.py` | deploy tool | deployments (production gated by approval policy) |
| `packages/security/scanner.py` | SAST regex rules | hardcoded-secret + string-built-SQL detection |
| `packages/security/threatmodel.py` | threat model helpers | STRIDE mapping backing `THREAT_MODEL.md` |

## Rules (enforced, not advisory)

- Default-deny: an agent holds `production access=false` unless a policy/approval grants it
  (`SECURITY.md` §Threat boundaries).
- Every tool call is parameterized (no `eval`, parameterized SQL only) and validated with
  pydantic v2 at API boundaries.
- CI secret-scan blocks `sk-live-/AKIA/ghp_`-shaped patterns from landing in code.

## Frontend

`ProjectDetail → security` tab renders `GET /{id}/security` findings;
`Knowledge → VULNS` drives the lifecycle (`POST /{id}/vulns/{iid}/status` with one of
`open/accepted/fixed/false_positive/suppressed` — `packages/security/vuln.py:VALID_STATUSES`).
