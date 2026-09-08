# Workflow Engine (v0.3)

Durable task-DAG execution: validate → persist (PENDING) → run ready levels → retry/cancel.

## Code

| Path | Symbol | Role |
|---|---|---|
| `packages/workflow/graph.py` | `TaskGraph.add_task`, `TaskGraph.levels()` | DAG + topological levels; `levels()` raises `ValueError` on cycle/unknown dep |
| `packages/workflow/engine.py` | `WorkflowEngine.create/get/start/retry_task/cancel` | SQLite-backed (`wf_workflows`) durable execution; `start` runs ready levels synchronously with a default completing handler |
| `packages/workflow/queue.py` | queue | ready-task scheduling |
| `apps/api/genesis_api/routers/workflows.py` | router prefix `/api/v1/projects` | HTTP surface (all auth-required, tenant-scoped via parent project row, audit-logged) |

## Endpoints (`routers/workflows.py`)

- `POST /{project_id}/workflows` (201) — body `{kind, tasks: [{id, agent, title, deps, max_attempts, timeout_s}]}`; cycle → 400 `dependency_cycle`, empty → 422.
- `GET /{project_id}/workflows?limit&offset` — `{items, total, limit, offset}`.
- `GET /{project_id}/workflows/{workflow_id}` — workflow + tasks + `levels`.
- `POST .../start` — executes ready levels; cancelled workflow → 409.
- `POST .../retry` — body `{"task_id": ...}` retries one failed task, `{}` retries all.
- `POST .../cancel` — non-terminal tasks become CANCELLED.

## Durability

`checkpoint → restart → resume`: task rows carry status/attempts in `wf_workflows`, so a
crashed `start` can be re-driven with `start`/`retry` without losing completed levels
(see `docs/DIAGRAMS.md` §6).

## Frontend

`apps/web/src/views/autonomy/WorkflowDag.tsx` (levels → columns, ✓/●/○/✕ glyphs, task
detail pane, start/retry/cancel + JSON create form) with clients
`createWorkflow/listWorkflows/getDurableWorkflow/startWorkflow/retryWorkflow/cancelWorkflow`
in `apps/web/src/api.ts`.
