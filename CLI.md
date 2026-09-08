# CLI (v0.3)

First-class CLI: `apps/cli/genesis.py` (stdlib only) + `scripts/genesis.ps1` wrapper.

```powershell
python apps/cli/genesis.py --api-url http://localhost:8000 --token $t status <project-id>
powershell -File scripts/genesis.ps1 verify-all --api-url http://localhost:8000
```

Auth via `--token` or `GENESIS_TOKEN`. `--json` prints raw JSON, otherwise
human-readable tables. Exit 0 ok · 1 check failure · 2 usage/API error.

| Command | Purpose |
|---|---|
| `init` | write `.genesis/config.json` |
| `project-create NAME --idea …` | create project |
| `run ID` / `status ID` | run factory / show project |
| `workflow ID` / `agents ID` | workflow tasks / agent runs |
| `test ID` / `security ID` / `review ID` | test runs / scans / issues |
| `deploy ID --strategy rolling\|blue-green\|canary --env staging` | strategic deploy |
| `rollback ID --reason …` | rollback project |
| `export ID --out file.zip` | download export ZIP |
| `logs ID` | project timeline |
| `validate` | health + ready + OpenAPI gate |
| `security-check` | redaction-check + scan note |
| `verify-all` | §61: PASS/WARN/FAIL per area with evidence |

## Scripts (`scripts/`, PowerShell 5.1)

| Script | Purpose |
|---|---|
| `scripts/setup.ps1` | first-time setup |
| `scripts/dev.ps1` | local dev boot (API + web) |
| `scripts/validate.ps1` | full gate: py_compile + pytest + secret-scan + web build + container |
| `scripts/demo.ps1` | demo walkthrough |
| `scripts/check003.py` | migration-003 preflight check |

## Everyday commands

```powershell
# backend (from apps/api)
uvicorn genesis_api.main:app --port 8000

# frontend (from apps/web)
npm run dev        # vite dev
npx tsc --noEmit   # typecheck (also runs as part of npm run build)
npm run build      # typecheck + vite build

# tests (from repo root)
pytest -q
```

## API-first operations

Every script-level operation has a REST equivalent under `/api/v1` (see `API.md`):
projects CRUD + run/pause/retry/approve/rollback, durable workflows
(`POST /{id}/workflows …/start|retry|cancel`), approvals/decide, policies,
budget, promote, workspace run/repair, timeline, incidents resolve, SBOM/builds,
memory, redaction-check (`GET /api/v1/org/redaction-check`).
