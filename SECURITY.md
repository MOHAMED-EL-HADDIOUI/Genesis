# SECURITY

## Threat boundaries
1. Tenant boundary: org_id on every row; cross-tenant read = 403 + audit (tests/test_auth.py, test_security.py).
2. Agent boundary: least-privilege tool permissions per agent; production access=false by default.
3. Execution boundary: generated code runs only in temp-dir sandbox (timeout, env-strip); never host.
4. Secret boundary: env-only; `.env` never committed; CI grep-scan blocks `sk-live-/AKIA/ghp_` patterns.

## Controls (implemented / specified)
- Auth: pbkdf2_hmac passwords, HMAC/JWT bearer tokens, rate-limited login, 401 without token.
- RBAC: owner/admin/developer/reviewer/viewer; every project resource authorized.
- Input: pydantic v2 at boundaries, parameterized SQL only, no `eval`.
- SAST: regex rules for hardcoded secrets + string-built SQL (tests/test_security.py is the executable mirror).
- Headers/CORS: security headers, CORS allowlist (`CORS_ORIGINS`).
- Deploy: no auto prod deploy without approval policy; rollback points preserved.

## Secret handling
Copy `.env.example` -> `.env`; keep `SECRET_KEY` 32+ random chars; rotate on leak;
CI fails the build if a secret pattern is found in code.

## Audit
Actor/action/project_id/timestamp/result on login, project creation, agent
execution, file modification, deployment, secret access, permission/policy
change, rollback.

## Pipeline v2 — factory redaction + evidence pipeline (v0.3, appended 2026-09-06)

The factory pipeline (`packages/orchestration/pipeline.py`: Generate → Test → Review →
Security → Fix → Validate → Deploy) now carries a redaction pass on every boundary it
crosses, so secrets that slip into prompts, errors, or audit metadata are neutralized
before they persist:

- `packages/security/redact.py` — `SECRET_PATTERNS` (labels + safe count exposed via
  `GET /api/v1/org/redaction-check`; patterns never leak material),
  `sanitize_event` (audit `meta_json` in `routers/knowledge.py:_audit` and
  `routers/governance.py`), `sanitize_error` (incident evidence/diagnosis/resolution).
- `packages/llm/sanitize.py` — `ContextSanitizer` redacts retrieved context before it
  reaches a provider prompt (`{redactions, dropped_files, kept_tokens}` accounting).
- `routers/safety.py` — `POST /org/secrets` stores values and returns only
  `{ref_id, name}`; `resolve_secret` is a server-side-only helper with **no HTTP
  route**; `GET /org/secrets` lists references (ids + names, never values).
- Vuln lifecycle (`packages/security/vuln.py:VALID_STATUSES =
  open/accepted/fixed/false_positive/suppressed`) gates what the Security stage can
  suppress vs. must fix; the quality gate still requires 0 critical vulns and 0 leaked
  secrets before promotion.
