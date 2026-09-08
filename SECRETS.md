# Secrets (v0.4)

`packages/secrets/`: `broker.py` (SecretBroker: lookup/authorize/short-lived
inject/redact/rotate/audit/expire) + `providers.py` (Env read-only,
HttpVaultProvider, AWS/GCP/Azure HTTPS shapes with credential chains).
Values enter execution envs only when policy allows; never LLM context, events,
logs, Git, artifacts, or errors (redaction enforced + leak-negative tests in
`tests/test_broker.py`).

API: `routers/safety.py` — grants CRUD/rotate/revoke/meta (values never
returned), redaction-check. Metadata in `secret_grants`; values in
`secrets_refs`. Rotation + expiry sweep included; integration contract for the
runtime in `packages/secrets/INTEGRATION.md`.

Status: Env + stub-Vault VERIFIED LOCALLY · Vault/AWS/GCP/Azure live SKIPPED
(no servers/credentials; explicit skip reasons in tests).
