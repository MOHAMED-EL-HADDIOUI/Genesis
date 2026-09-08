# Repository Engine (v0.3)

Workspaces, git traceability, indexing, and change-impact analysis.

## Code

| Path | Symbol | Role |
|---|---|---|
| `packages/workspace/manager.py` | `WorkspaceManager.create/list/run/source_dir` | isolated per-project source tree (`workspaces/<project_id>`); `create` seeds `greenfield`, `fixture:<name>`, or an existing path |
| `packages/workspace/impact.py` | `TestImpactAnalyzer(src).analyze(path)` | minimal test set affected by changing `path` → `GET /{id}/impact` |
| `packages/workspace/intel2.py` | `where_implemented`, `callers_of`, `what_breaks` | symbol locate / callers / reverse-dep analysis → `GET /{id}/intel2/{symbols,callers,breaks}` |
| `packages/workspace/classify.py` | classify | failure classification feeding the repair loop |
| `packages/workspace/patch.py` | `make_patch`, `apply_patch` | diff build/apply used by FixLoop |
| `packages/workspace/fixloop.py` | `FixLoop.repair(...)` | bounded autonomous repair (see `SANDBOX.md` budgets) |
| `packages/git/integration.py` | `commit_as_agent`, `diff`, `log` (`log_trace` fallback) | CLI-backed traceable commits; factory auto-commits generated code |
| `packages/context/indexer.py` | `index_repo(root)` | repo symbol index |
| `packages/context/graph.py` | `add_edge`, `neighbors` | dependency/knowledge graph edges |
| `packages/context/manager.py` | `get_relevant(task, root, k)` | task-relevant context retrieval |

## Endpoints

- `apps/api/genesis_api/routers/workspace.py` (prefix `/api/v1/projects`): `POST/GET
  /{id}/workspace`, `POST /{id}/workspace/run`, `POST /{id}/repair`, `GET
  /{id}/impact`, `GET /{id}/intel2/{symbols,callers,breaks}`.
- `apps/api/genesis_api/routers/git.py` (prefix `/api/v1/projects`): `GET
  /{id}/git/{diff,log}`, `POST /{id}/git/commit`.

## Frontend

`Workspace.tsx` (files, run/repair, impact + intel2) and the `files` tab
(`GET /{id}/files`) in `ProjectDetail`.
