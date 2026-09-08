# API reference (v1, base `/api/v1`)

Auth: `Authorization: Bearer <token>`. Errors `{error:{code,message,details}}`
(400/401/403/404/409/422/500). Lists `{data,pagination}`.

| Method | Path | Body | OK |
|---|---|---|---|
| POST | /auth/register | {email,password,org_name} | 201 {token,user,org} |
| POST | /auth/login | {email,password} | 200 {token} |
| POST | /auth/keys | {name} | 201 {api_key} |
| GET | /auth/me | — | 200 {user} |
| POST | /projects | {name,idea} | 201 {id,...} |
| GET | /projects | — | 200 {data[]} |
| GET | /projects/:id | — | 200 \| 403 cross-tenant |
| POST | /projects/:id/run | {} | 202 |
| POST | /projects/:id/pause\|cancel\|approve\|retry\|rollback | {} | 200 |
| GET | /projects/:id/workflow | — | 200 |
| GET | /projects/:id/agents | — | 200 |
| GET | /projects/:id/artifacts | — | 200 |
| GET | /projects/:id/issues | — | 200 |
| GET | /projects/:id/tests | — | 200 |
| GET | /projects/:id/security | — | 200 |
| GET | /projects/:id/deployments | — | 200 |
| GET | /projects/:id/files | — | 200 |
| GET | /projects/:id/metrics | — | 200 |
| GET | /projects/:id/decisions | — | 200 |
| GET | /stream?project_id= | SSE | events |
| GET | /metrics | — | 200 |
| GET | /health, /ready | — | 200 |
| GET | /openapi.json | — | must include /api/v1/projects (tests/test_contract.py) |
