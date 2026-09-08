# Policy Engine (v0.3)

Org-scoped governance policies plus the approval-gated promotion flow.

## Code

| Path | Symbol | Role |
|---|---|---|
| `packages/runtime/policy.py` | `PolicyEngine` (+ `ensure_defaults`), `list_policies/get_policy/create_policy/update_policy/delete_policy` | SQLite policy store with `_deep_merge` overrides; seeds `genesis-defaults` on first list |
| `apps/api/genesis_api/routers/governance.py` | `_ensure_governance_tables`, `_approval_out`, `_matches_deployment` | HTTP surface; every mutation writes an `audit_logs` row and publishes on the event bus |

## Endpoints (`routers/governance.py`, all auth-required)

- `GET /api/v1/org/policies` — seeds + lists `{org_id, items, total}`.
- `POST /api/v1/org/policies` (201) — `{name, rules, enabled}`; dup → 409.
- `PUT /api/v1/org/policies/{name}` — patch rules/enabled; missing → 404.
- `DELETE /api/v1/org/policies/{name}` (204).
- `GET /api/v1/projects/{id}/approvals` — newest-first `{items}`.
- `POST .../approvals` (201) — opens `decision: pending`.
- `POST .../approvals/{approval_id}/decide` — `{approve, reason}` → `approved/rejected`, approver = caller.
- `POST /api/v1/projects/{id}/promote` (201, or 202 `{approval_required: true}`) — non-production promotes directly; **production requires an approved `production-deployment` approval referencing the deployment**, otherwise it opens one and returns 202.

## Frontend

Global `Policies` nav + `ProjectDetail → policies` tab (`Policies.tsx`: table, enable
toggle, create/delete) and `→ approvals` tab (`Approvals.tsx`: queue, request form,
approve/reject with reason). Clients: `listPolicies/createPolicy/updatePolicy/
deletePolicy/listApprovals/requestApproval/decideApproval/promoteDeployment`.
