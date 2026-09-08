# Sandbox (v0.3)

Generated code never runs on the host — only inside isolated, time-boxed execution.

## Code

| Path | Symbol | Role |
|---|---|---|
| `packages/sandbox/runner.py` | runner | temp-dir subprocess isolation (env-strip, timeout) for factory test runs |
| `packages/workspace/sandbox2.py` | `sanitized_env()`, `run(...)` | workspace command sandbox: scrubbed env, output truncation (`_truncate`), process-tree kill (`_kill_tree`), hard timeout |
| `packages/workspace/manager.py` | `WorkspaceManager.create/list/run/source_dir` | per-project workspace directory under `workspaces/` |

## Budgets

- `workspace/run` caps `timeout` at 1–120s per request (`routers/workspace.py`).
- `workspace/repair` runs `FixLoop(max_attempts=5, timeout_s=30)` under a 120s
  request budget (`REPAIR_BUDGET_S` in `routers/workspace.py`).

## Frontend

`ProjectDetail → workspace` tab (`Workspace.tsx`): create/re-seed, file list, run +
repair with the failing command, all against `POST /{id}/workspace[/run]` and
`POST /{id}/repair`.
