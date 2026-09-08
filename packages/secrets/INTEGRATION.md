# Secret Broker → Runtime Integration (v0.4 C2 → C1)

The SECRET BROKER owns secret values. The cloud runtime (C1) must **never**
read `secrets_refs` directly — it calls one frozen function:

```python
from packages.secrets.broker import SecretBroker

broker = SecretBroker(conn, org_id, actor="runtime")
env = broker.inject_for_runtime(spec_secrets, policy_ok, context=None)
```

## Signature (frozen — C1 may rely on it, no cross-edits needed)

```python
SecretBroker(conn, org_id, providers=None, actor="system")
broker.inject_for_runtime(
    spec_secrets: list[str | dict],  # ["DB_PASSWORD"] or [{"name": "db-pass", "env": "DB_PASSWORD"}]
    policy_ok: bool = False,         # policy-engine decision; False -> SecretDenyError + audit
    context: dict | None = None,     # {"agent": ..., "task": ...} for audit metadata
) -> dict[str, str]                  # {ENV_KEY: value} — in-memory only, never logged
```

## Contract

1. `spec_secrets` items: plain grant name (`"DB_PASSWORD"` → env key
   `"DB_PASSWORD"`) or mapping `{"name": <grant>, "env": <ENV_KEY>}`.
   Lookup is case-insensitive against live (non-expired) grants.
2. `policy_ok` **must** come from the policy engine. When falsy the call
   raises `SecretDenyError` (a `PermissionError`) and audits
   `secret.inject_denied` with metadata only.
3. Returned values live **only** in the returned dict. The broker audits
   `secret.inject` with env-key *names*, never values. C1 must:
   - pass the dict straight into the container/process env,
   - never print, log, persist, or fan out values to events/artifacts,
   - run outputs through `broker.redact_all(text)` before storing logs.
4. Expired grants (`expires_at` past) behave as absent → `KeyError`
   (audited as `secret.inject_denied` / `no_live_grant`).
5. Providers are resolved server-side (`env`, `vault`, `aws`, `gcp`,
   `azure`); missing cloud credentials raise `UnavailableError`.

## Gateway hook point (suggested, C1-owned)

Inside `packages/runtime/gateway.py::ToolGateway.call` (or the C1 runtime
launcher), after the policy gate passes:

```python
from packages.secrets.broker import SecretBroker
broker = SecretBroker(conn, org, actor=agent)
extra_env = broker.inject_for_runtime(task_spec.get("secrets") or [],
                                      policy_ok=bool(decision.get("allowed")),
                                      context={"agent": agent, "task": task_id})
```

C1 may ignore this hook entirely — nothing on the broker side changes.
