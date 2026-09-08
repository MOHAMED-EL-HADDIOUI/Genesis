# Memory (v0.3)

Scoped key/value memory for agents and operators.

## Code

| Path | Symbol | Role |
|---|---|---|
| `packages/knowledge/memory.py` | `VALID_SCOPES = ("global", "org", "project", "agent")`, `put/get/recent` | store; unknown scope → `ValueError` (422 over HTTP) |
| `packages/knowledge/adr.py` | `list_adrs`, `seed_default_adrs`, `write_adr`, `render_markdown` | architecture decision records (0001/0002 defaults) |
| `packages/knowledge/timeline.py` | `timeline(conn, project_id, limit)` | newest-first union of audit + deployments + tests + incidents + approvals |
| `packages/knowledge/trace.py` | `query`, `seed_trace`, `answer_implementation/tests/deployment` | requirement→implementation→test→deployment link graph |
| `packages/knowledge/incidents.py` | `list_incidents`, `open_incident`, `add_event`, `resolve` | incident lifecycle |
| `apps/api/genesis_api/routers/knowledge.py` | router prefix `/api/v1/projects` | HTTP surface (auth-required, tenant-scoped; audit rows sanitized via `redact.sanitize_event`) |

## Endpoints (`routers/knowledge.py`)

- `GET /{id}/memory?scope&key&agent` — one entry by `key`, else recent entries; bad scope → 422, missing key → 404.
- `POST /{id}/memory` (201) — `{key, value, scope, agent}`.
- `GET /{id}/timeline?limit`, `GET+POST /{id}/trace`, `GET /{id}/adrs`,
  `POST /{id}/adrs/seed` (idempotent 0001/0002), `POST /{id}/adrs`,
  `GET /{id}/adrs/{num}/markdown`.
- `GET /{id}/sbom` (builds from `files` + persists to `sboms`), `GET+POST /{id}/builds`.
- `GET /{id}/vulns`, `POST /{id}/vulns/{iid}/status` (one of `VALID_STATUSES`).
- `GET /{id}/incidents`, `POST /{id}/incidents`, `POST /{id}/incidents/from-deployment`
  (deployment must be `failed/rolled_back`, else 409), `POST /{id}/incidents/{iid}/resolve`.

## Frontend

`Timeline.tsx` (immutable feed), `Incidents.tsx` (list + detail + resolve),
`Knowledge.tsx` (trace, ADRs, SBOM, builds, memory put/get, vuln transitions,
export manifest/ZIP best-effort).
