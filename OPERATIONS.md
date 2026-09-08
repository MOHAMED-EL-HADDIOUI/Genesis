# Operations (v0.3)

Run, observe, and recover Genesis in production.

## Health + metrics

- `GET /api/v1/health` (no auth) — liveness + version.
- `GET /api/v1/ready` — SQLite reachability probe (503 when down).
- `GET /api/v1/metrics` (auth, `routers/system.py`) — `{version, uptime_seconds,
  tables: {row counts}, model_spend_usd}`. JSON only in this cut: there is **no**
  Prometheus-text route, so the frontend `getPromText()` best-effort scrape returns
  `null` and falls back to this endpoint; `getSystemMetrics()` is the supported client.
- `packages/observability/metrics.py:collect` and `billing.py:spend_by_project/
  spend_by_agent/budget_status` back the dashboard KPIs (`GET /api/v1/metrics` global
  summary + `GET /{id}/metrics` per project).

## Budgets

`GET /{id}/budget` → `{spent, limit, pct, state}` (`ok/warn/blocked`,
`packages/runtime/budget.py:check_budget`). `blocked` stops new agent runs until the
limit is raised. UI: `Costs.tsx` warn/block banners.

## Deploy + promote + rollback

- Strategies: rolling / blue-green / canary with health-gated advance and auto-rollback
  (`routers/deploys.py`: `POST /{id}/deployments/advanced`, `.../{dep}/advance|rollback`).
- `POST /{id}/promote`: production requires an approved `production-deployment`
  approval, else 202 + auto-opened request (`routers/governance.py`).
- `POST /{id}/rollback` preserves rollback points; failed/rolled-back deployments can
  open a timeline-visible incident via `POST /{id}/incidents/from-deployment`.

## Incidents

Open (`POST /{id}/incidents`), attach deployment evidence (`from-deployment`),
resolve with diagnosis + resolution (`POST /{id}/incidents/{iid}/resolve`).
UI: `Incidents.tsx` list + detail + resolve.

## Events

- Poll: `GET /api/v1/events?project_id&limit` (JSON).
- Stream: `GET /api/v1/stream?project_id=…` (SSE; `?token=` accepted since
  `EventSource` cannot set headers). UI subscribes in `ProjectDetail` and renders the
  live log tail.

## Database

SQLite WAL by default, portable to Postgres via `DATABASE_URL`. Migration 003 adds the
v0.3 tables (`sboms`, `builds`, vuln issue columns — see `scripts/check003.py`).
