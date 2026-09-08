"""Agent trust matrix + privileged-action gate (v0.4 C4).

``TRUST_MATRIX`` assigns every factory agent a risk level, permissions,
tools, models, environments, and networks. ``check()`` gates an
``(agent, action, context)`` triple: environment allow-list first, then
the privileged-action approval gate, merged with a best-effort
:class:`PolicyEngine` evaluation. Stdlib only.
"""

from __future__ import annotations

from typing import Any

try:
    from packages.runtime.policy import PolicyEngine
except ImportError:  # packages/ dir on sys.path (server boot)
    try:
        from runtime.policy import PolicyEngine  # type: ignore[no-redef]
    except ImportError:
        PolicyEngine = None  # type: ignore[assignment,misc]

#: Actions that always need a human approval, mapped to approval kinds.
PRIVILEGED_ACTIONS: dict[str, str] = {
    "prod-deploy": "production-deployment",
    "cloud-create": "cloud-create",
    "secret-access": "secret-access",
    "db-migration": "db-migration",
    "iam-mod": "iam-mod",
    "net-config": "net-config",
    "sec-exception": "security-exception",
    "self-mod": "self-modification",
}

#: Policy-engine action evaluated per privileged action (best-effort merge).
_POLICY_ACTION: dict[str, str] = {
    "prod-deploy": "production-deployment",
    "sec-exception": "production-deployment",
}

_DEFAULT_ENTRY: dict[str, Any] = {
    "risk_level": "medium",
    "permissions": ["read"],
    "allowed_tools": ["read", "search"],
    "allowed_models": ["*"],
    "allowed_envs": ["development"],
    "allowed_networks": [],
}


def _entry(risk: str, permissions: list[str], tools: list[str],
           models: list[str], envs: list[str], networks: list[str]) -> dict[str, Any]:
    return {"risk_level": risk, "permissions": permissions,
            "allowed_tools": tools, "allowed_models": models,
            "allowed_envs": envs, "allowed_networks": networks}


_SEC_MODELS = ["claude-3-5-sonnet-latest", "claude-3-5-haiku-latest",
               "gpt-4o", "local-template"]

TRUST_MATRIX: dict[str, dict[str, Any]] = {
    # -- security agents (high risk, security-capable models only) --
    "security-agent": _entry("high", ["read", "execute"],
                             ["read", "search", "security"],
                             list(_SEC_MODELS), ["development", "staging"], ["internal"]),
    "security_auditor": _entry("high", ["read", "execute"],
                               ["read", "search", "security"],
                               list(_SEC_MODELS), ["development", "staging"], ["internal"]),
    "threat_modeler": _entry("high", ["read"],
                             ["read", "search"],
                             list(_SEC_MODELS), ["development", "staging"], ["internal"]),
    # -- deployment agents (prod restricted: prod only with approval) --
    "deployment-agent": _entry("high", ["read", "execute"],
                               ["read", "deploy", "git", "search"],
                               ["*"], ["development", "staging", "production"], ["internal"]),
    "deployment_agent": _entry("high", ["read", "execute"],
                               ["read", "deploy", "git", "search"],
                               ["*"], ["development", "staging", "production"], ["internal"]),
    "release_manager": _entry("high", ["read", "execute"],
                              ["read", "git", "deploy", "search"],
                              ["*"], ["development", "staging", "production"], ["internal"]),
    "devops_engineer": _entry("medium", ["read", "write", "execute"],
                              ["read", "write", "shell", "build", "search"],
                              ["*"], ["development", "staging"], ["internal"]),
    # -- docs agents (low risk, never prod) --
    "docs-agent": _entry("low", ["read", "write"],
                         ["read", "write", "search"],
                         ["*"], ["development"], []),
    "doc_writer": _entry("low", ["read", "write"],
                         ["read", "write", "search"],
                         ["*"], ["development"], []),
    # -- builders / reviewers --
    "backend_dev": _entry("medium", ["read", "write", "execute"],
                          ["read", "write", "shell", "test", "search", "build"],
                          ["*"], ["development", "staging"], ["internal"]),
    "frontend_dev": _entry("medium", ["read", "write"],
                           ["read", "write", "search", "build"],
                           ["*"], ["development"], []),
    "fixer": _entry("medium", ["read", "write", "execute"],
                    ["read", "write", "shell", "test", "search", "security"],
                    ["*"], ["development", "staging"], ["internal"]),
    "test_engineer": _entry("low", ["read", "write", "execute"],
                            ["read", "write", "shell", "test", "search"],
                            ["*"], ["development"], []),
    "code_reviewer": _entry("low", ["read"], ["read", "search"],
                            ["*"], ["development"], []),
    "qa_reviewer": _entry("low", ["read", "execute"], ["read", "search", "test"],
                          ["*"], ["development", "staging"], []),
    "orchestrator": _entry("medium", ["read", "execute"],
                           ["search", "git", "deploy"],
                           ["*"], ["development", "staging"], ["internal"]),
}


def get_entry(agent: str) -> dict[str, Any]:
    """Return the trust entry for ``agent`` (default least-privilege)."""
    return dict(TRUST_MATRIX.get(str(agent), _DEFAULT_ENTRY))


def check(action: str, agent: str, context: dict[str, Any] | None = None,
          conn=None, org_id: str = "") -> dict[str, Any]:
    """Gate ``(agent, action, context)`` → ``{allowed, need_approval, ...}``.

    Environment allow-list is enforced first (docs agents never get prod;
    deployment agents get prod only with approval). Privileged actions
    always set ``need_approval`` and carry an ``approval_kind``. When
    ``conn``/``org_id`` are supplied the :class:`PolicyEngine` verdict is
    merged in (deny wins, approval-required propagates); engine errors
    degrade to allow-with-matrix-verdict.
    """
    ctx = dict(context or {})
    act = str(action or "")
    entry = get_entry(agent)
    env = str(ctx.get("environment") or ctx.get("env") or "development").lower()
    reasons: list[str] = []
    allowed = True
    need_approval = False

    # --- 1. environment allow-list -------------------------------------
    if env not in [e.lower() for e in entry["allowed_envs"]]:
        allowed = False
        reasons.append(f"agent {agent!r} may not act in environment {env!r}")
    elif act in ("prod-deploy", "production-deployment",
                 "production_deployment", "deploy-production") or env == "production":
        if agent in ("deployment-agent", "deployment_agent", "release_manager"):
            need_approval = True
            reasons.append("production deployment by deployment agent requires approval")

    # --- 2. privileged-action gate --------------------------------------
    approval_kind = PRIVILEGED_ACTIONS.get(act)
    if act in PRIVILEGED_ACTIONS:
        need_approval = True
        reasons.append(f"privileged action {act!r} requires approval (kind={approval_kind})")

    # --- 3. policy-engine merge (best-effort) ----------------------------
    if conn is not None and PolicyEngine is not None:
        try:
            engine = PolicyEngine(conn, org_id or ctx.get("org_id", ""))
            policy_action = _POLICY_ACTION.get(act, act)
            decision = engine.evaluate(policy_action, {"environment": env, **ctx})
            if not decision.get("allowed", True):
                allowed = False
                reasons.extend(decision.get("reasons") or ["policy denied"])
            if decision.get("approval_required"):
                need_approval = True
                reasons.extend(decision.get("reasons") or ["policy requires approval"])
        except Exception:
            reasons.append("policy engine unavailable: matrix verdict stands")

    return {"allowed": allowed, "need_approval": need_approval,
            "reasons": reasons, "approval_kind": approval_kind,
            "risk_level": entry["risk_level"], "agent": agent, "action": act,
            "environment": env}


__all__ = ["PRIVILEGED_ACTIONS", "TRUST_MATRIX", "check", "get_entry"]
