# Genesis v0.2.0 — closing-the-gap addendum

New since v0.1.0. All endpoints versioned under `/api/v1`, all covered by pytest.

## 1. OAuth login (GitHub + Google)

- `GET /api/v1/auth/oauth/{github|google}/start` → `{authorization_url, state}`.
  `state` = timestamp + HMAC-SHA256 (SECRET_KEY), 10-min TTL.
  501 `{code:not_configured}` when `OAUTH_{GITHUB|GOOGLE}_CLIENT_ID/SECRET` unset.
- `POST /api/v1/auth/oauth/{provider}/callback` `{code, state}` → verifies state,
  exchanges code (stdlib urllib), fetches userinfo (GitHub `/user` + `/user/emails`
  fallback; Google OpenID userinfo), requires verified email, find-or-creates user +
  personal org, links `oauth_accounts`, returns standard `TokenOut`.
- Configure: `OAUTH_GITHUB_CLIENT_ID/SECRET`, `OAUTH_GOOGLE_CLIENT_ID/SECRET`,
  `OAUTH_REDIRECT_BASE` (default `http://localhost:8000/api/v1/auth/oauth`).

## 2. Deployment strategies

- `POST /api/v1/projects/:id/deployments/advanced`
  `{environment, strategy: rolling|blue-green|canary, version, health_url}` →
  running deployment with traffic `rolling=100 / blue-green=0 / canary=10`.
- `POST /api/v1/projects/:id/deployments/:dep/advance` — health-gated promotion:
  canary `10→50→100→healthy`; blue-green flips to 100 and supersedes the previous
  live deployment; rolling goes healthy immediately. Health = GET `health_url`
  (5s timeout; empty URL counts as pass). On failure: `failed` → automatic
  `rolled_back` + `deployment.rolled_back` event + audit row.
- `POST /api/v1/projects/:id/deployments/:dep/rollback` — manual rollback.
- Cloud note: the strategy engine is provider-agnostic; the local provider runs
  health checks inline. A cloud provider (AWS/Azure/GCP) plugs in at
  `routers/deploys.py::_check_health` + manifest build — no cloud credentials
  exist in this environment, so only the local provider is active.

## 3. Repo intelligence

- `GET /api/v1/projects/:id/risk?limit=` — predictive hotspots:
  `score = 100·(0.45·complexity/25 + 0.25·size/8000 + 0.35·(no tests) + issue load)`.
  Scores ≥70 auto-file `risk-agent` issues (max 5/call, idempotent by title).
- `GET /api/v1/projects/:id/search?q=` — TF-IDF cosine search over path + content
  tokens with snippets; answers "where is authentication implemented?".

## 4. Live LLM path

- `packages/llm/providers.py` adapters perform real HTTPS (stdlib urllib) when keys
  (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GOOGLE_API_KEY`) are set; proven by
  `tests/test_llm_live.py` against a local stub OpenAI server (real HTTP round-trip).
- `genesis_api/factory.py` routes every agent through `ModelRouter`
  (reasoning for architecture/review, security for security-agent, fast otherwise,
  ≤$0.05/call) and falls back to the deterministic local engine on any failure —
  so offline runs are byte-identical to before, while keyed runs record the real
  `provider:model`, tokens and cost in `agent_runs` + `model_usage`.

## 5. Git traceability

- `GET /projects/:id/git/diff|log`, `POST /projects/:id/git/commit`
  `{message, agent}` — audited, tenant-scoped; factory auto-commits generated code.
