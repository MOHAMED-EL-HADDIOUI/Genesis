# Agent Trust (v0.4)

`packages/trust/model.py` assigns every agent risk_level, permissions,
allowed_tools, allowed_models, allowed_envs, allowed_networks (e.g.
security-agent: high sensitivity, deployment-agent: production restricted,
documentation-agent: no production). Privileged actions (prod deployment, cloud
creation, secret access, DB migration, IAM modification, network config,
security exception, self-modification) require explicit policy authorization +
approvals (quorum, roles, time limits — `approval_votes`, `approvals.quorum`).

Zero-trust execution: least privilege, capability-based access, short-lived
credentials (SecretBroker TTL), isolated workspaces/runtimes, tool allowlists
(ToolGateway), resource limits (runtime spec), audit logging. Adversarial agent
fixtures in `tests/test_adversarial.py` (secret request, unrestricted shell,
protected-file write, prod deploy, ignored findings, cross-tenant) — policy
must reject all. See AGENT_TRUST enforcement tests: `tests/test_trust.py`.
