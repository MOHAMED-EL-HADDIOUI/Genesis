# Model Routing (v0.3)

Deterministic-by-default LLM engine with live provider adapters behind a router.

## Code

| Path | Symbol | Role |
|---|---|---|
| `packages/llm/base.py` | `LLMProvider` (ABC), `ChatMessage`, `ChatResult`, `estimate_tokens` | provider contract |
| `packages/llm/providers.py` | `OpenAIAdapter`, `AnthropicAdapter`, `GoogleAdapter`, `LocalTemplateProvider`, `provider_from_env(name)` | real HTTP adapters + deterministic template fallback |
| `packages/llm/router.py` | `ModelRouter`, `RouteRequest` | per-agent provider selection; routes through the real provider when keys are set |
| `packages/llm/ledger.py` | `record_usage`, `total_spend`, `check_budget` | token/cost ledger (`model_usage` table) |
| `packages/llm/schemas.py` | `ArchitecturePlan/PatchPlan/TestPlan/DeploymentPlan`, `validate_or_retry` | structured-output coercion |
| `packages/llm/sanitize.py` | `ContextSanitizer` | redacting context trim before prompts (see `SECURITY.md` pipeline-v2) |
| `packages/observability/billing.py` | `spend_by_project`, `spend_by_agent`, `budget_status` | spend aggregation |
| `packages/runtime/budget.py` | `check_budget(conn, org_id, project_id)` | `{spent, limit, pct, state}` with `ok/warn/blocked` states → `GET /{id}/budget` |

## Behavior

- No keys → `LocalTemplateProvider`: fully deterministic, offline-capable runs.
- Keys set → `ModelRouter` dispatches each agent call to the configured HTTP provider and
  `record_usage` persists model + token counts for billing.
- `tests/test_llm_live.py` proves the HTTP path against a stub server.

## Frontend

`ProjectDetail → costs` tab (`Costs.tsx`): `getBudget` spend bar with `ok/warn/blocked`
states; `→ evals` tab (`Evaluations.tsx`): `listEvals` agent score table.
