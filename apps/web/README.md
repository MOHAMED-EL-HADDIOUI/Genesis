# Genesis Control Center (apps/web)

Dark developer control-center for the Genesis Software Factory. Dense technical UI — no chat, no gradients.

## Stack

Vite 6 + React 18 + TypeScript (strict). Minimal deps: `react`, `react-dom` (+ dev: `vite`, `@vitejs/plugin-react`, `typescript`, `@types/*`).

## Run

```sh
npm install
npm run dev      # http://localhost:5173 (proxies /api -> :8000)
npm run build    # tsc --noEmit + vite build
```

## Config

- `VITE_API_URL` (default `http://localhost:8000`). See `.env.example`.
- Auth token stored in `localStorage` key `genesis_token`, sent as `Authorization: Bearer …`.

## Views (router-lite via state, no react-router)

- **Dashboard** — factory KPIs (`GET /api/v1/metrics`), recent projects.
- **Projects** — paginated `GET /api/v1/projects`, create form (`POST`), pagination.
- **ProjectDetail** — header + run controls (`run|pause|cancel|approve|retry|rollback`), tabs:
  Overview · Workflow (`/:id/workflow`) · Agents (`/:id/agents`) · Artifacts (`/:id/artifacts`) ·
  Files (`/:id/files`) · Tests (`/:id/tests` + `/:id/issues`) · Security (`/:id/security`) ·
  Deployments (`/:id/deployments`) · Logs (SSE) · Metrics (`/:id/metrics` + `/:id/decisions`).
- **Settings** — API base display, token editor, login/register/me, API key creation.

## Live updates

`subscribeToStream()` in `src/api.ts` opens `EventSource(GET /api/v1/stream?project_id=…)`.
Workflow phases patch in place on `workflow.*`/`phase.*` events; every event appends to the Logs tab (`LogTail`, role=log).

## Design tokens

`src/tokens.css`: `--bg #0b0e14`, panels `#131826/#171d2e`, accent teal `#2dd4bf`, warn amber `#f5b544`, danger `#f0665f`, mono stack, status dots, responsive grid (320/768/1024/1440).

## Backend contract

Expects FastAPI at `:8000` per `SYSTEM_ARCHITECTURE.md §5`: auth, projects CRUD + transitions, workflow/agents/artifacts/issues/tests/security/deployments/files/metrics/decisions, `GET /api/v1/stream` (SSE), `GET /api/v1/metrics`, `GET /health`, `GET /ready`. Errors `{error:{code,message,details}}`, lists `{data,pagination}`.
