"""Policy engine + CRUD over the ``policies`` table (v0.3 B2).

Default policy ``genesis-defaults`` (per org)::

    {"deployment": {"production": {"require_approval": True},
                    "block_on_critical": True},
     "code": {"max_changed_files_without_approval": 20},
     "agents": {"shell": {"production": False}}}
"""

from __future__ import annotations

import copy
import json
from datetime import datetime, timezone
from typing import Any

DEFAULT_POLICY_NAME = "genesis-defaults"

DEFAULT_RULES: dict[str, Any] = {
    "deployment": {"production": {"require_approval": True}, "block_on_critical": True},
    "code": {"max_changed_files_without_approval": 20},
    "agents": {"shell": {"production": False}},
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _gen_id() -> str:
    import uuid

    return uuid.uuid4().hex


def _ensure_table(conn) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS policies ("
        " id TEXT PRIMARY KEY, org_id TEXT NOT NULL, name TEXT NOT NULL DEFAULT '',"
        " rules_json TEXT NOT NULL DEFAULT '{}', enabled INTEGER NOT NULL DEFAULT 1,"
        " created_at TEXT NOT NULL, updated_at TEXT NOT NULL,"
        " UNIQUE(org_id, name))"
    )


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for key, val in override.items():
        if isinstance(val, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], val)
        else:
            out[key] = copy.deepcopy(val)
    return out


def list_policies(conn, org_id: str) -> list[dict[str, Any]]:
    """Return all policies for ``org_id`` (decoded ``rules``)."""
    _ensure_table(conn)
    rows = conn.execute(
        "SELECT * FROM policies WHERE org_id = ? ORDER BY name ASC", (str(org_id),)
    ).fetchall()
    return [_row_to_dict(r) for r in rows]


def get_policy(conn, org_id: str, name: str) -> dict[str, Any]:
    """Return one policy by name (raises KeyError)."""
    _ensure_table(conn)
    row = conn.execute(
        "SELECT * FROM policies WHERE org_id = ? AND name = ?", (str(org_id), str(name))
    ).fetchone()
    if row is None:
        raise KeyError(f"unknown policy: {name!r}")
    return _row_to_dict(row)


def create_policy(
    conn,
    org_id: str,
    name: str,
    rules: dict[str, Any] | None = None,
    enabled: bool = True,
) -> dict[str, Any]:
    """Insert a policy (raises ValueError on duplicate name)."""
    _ensure_table(conn)
    if not str(name).strip():
        raise ValueError("policy name is required")
    now = _now()
    try:
        conn.execute(
            "INSERT INTO policies(id, org_id, name, rules_json, enabled, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                _gen_id(),
                str(org_id),
                str(name),
                json.dumps(rules or {}, separators=(",", ":")),
                1 if enabled else 0,
                now,
                now,
            ),
        )
    except Exception as exc:
        raise ValueError(f"policy {name!r} already exists") from exc
    try:
        conn.commit()
    except Exception:
        pass
    return get_policy(conn, org_id, name)


def update_policy(
    conn,
    org_id: str,
    name: str,
    rules: dict[str, Any] | None = None,
    enabled: bool | None = None,
) -> dict[str, Any]:
    """Patch rules/enabled for one policy (raises KeyError if missing)."""
    _ensure_table(conn)
    current = get_policy(conn, org_id, name)  # raises KeyError
    merged_rules = _deep_merge(current["rules"], rules) if rules is not None else current["rules"]
    flag = current["enabled"] if enabled is None else bool(enabled)
    conn.execute(
        "UPDATE policies SET rules_json = ?, enabled = ?, updated_at = ?"
        " WHERE org_id = ? AND name = ?",
        (json.dumps(merged_rules, separators=(",", ":")), 1 if flag else 0, _now(), str(org_id), str(name)),
    )
    try:
        conn.commit()
    except Exception:
        pass
    return get_policy(conn, org_id, name)


def delete_policy(conn, org_id: str, name: str) -> None:
    """Delete one policy (raises KeyError if missing)."""
    _ensure_table(conn)
    cur = conn.execute(
        "DELETE FROM policies WHERE org_id = ? AND name = ?", (str(org_id), str(name))
    )
    if cur.rowcount == 0:
        raise KeyError(f"unknown policy: {name!r}")
    try:
        conn.commit()
    except Exception:
        pass


def _row_to_dict(row: Any) -> dict[str, Any]:
    try:
        data = {k: row[k] for k in row.keys()}
    except AttributeError:
        data = dict(row)
    try:
        rules = json.loads(data.get("rules_json") or "{}")
    except (ValueError, TypeError):
        rules = {}
    data["rules"] = rules if isinstance(rules, dict) else {}
    data["enabled"] = bool(data.get("enabled", 1))
    return data


class PolicyEngine:
    """Evaluate actions against an org's enabled policies."""

    def __init__(self, conn, org_id: str) -> None:
        self.conn = conn
        self.org_id = str(org_id)

    def ensure_defaults(self) -> dict[str, Any]:
        """Seed ``genesis-defaults`` when missing; return it."""
        _ensure_table(self.conn)
        row = self.conn.execute(
            "SELECT * FROM policies WHERE org_id = ? AND name = ?",
            (self.org_id, DEFAULT_POLICY_NAME),
        ).fetchone()
        if row is None:
            return create_policy(
                self.conn, self.org_id, DEFAULT_POLICY_NAME, copy.deepcopy(DEFAULT_RULES), True
            )
        return _row_to_dict(row)

    def merged_rules(self) -> dict[str, Any]:
        """Deep-merge all enabled policies (seed defaults first)."""
        self.ensure_defaults()
        merged: dict[str, Any] = {}
        for policy in list_policies(self.conn, self.org_id):
            if policy.get("enabled"):
                merged = _deep_merge(merged, policy.get("rules") or {})
        return merged

    def evaluate(self, action: str, context: dict[str, Any] | None = None) -> dict[str, Any]:
        """Evaluate ``action`` → ``{allowed, reasons, approval_required}``."""
        ctx = dict(context or {})
        rules = self.merged_rules()
        allowed = True
        approval_required = False
        reasons: list[str] = []
        act = str(action or "")

        if act in ("tool-use", "tool_use"):
            tool = str(ctx.get("tool") or "")
            env = str(ctx.get("environment") or ctx.get("env") or "development")
            shell_rules = ((rules.get("agents") or {}).get("shell") or {})
            if tool == "shell" and env == "production" and shell_rules.get("production") is False:
                allowed = False
                reasons.append("shell tool is disabled in production")
        elif act in ("production-deployment", "production_deployment", "deploy-production"):
            prod = ((rules.get("deployment") or {}).get("production") or {})
            if prod.get("require_approval"):
                approval_required = True
                reasons.append("production deployment requires approval")
            if (rules.get("deployment") or {}).get("block_on_critical") and int(
                ctx.get("critical_findings") or 0
            ) > 0:
                allowed = False
                reasons.append("blocked: critical security findings remain")
        elif act in ("code-change", "code_change"):
            try:
                limit = int((rules.get("code") or {}).get("max_changed_files_without_approval", 20))
            except (TypeError, ValueError):
                limit = 20
            try:
                changed = int(ctx.get("changed_files") or 0)
            except (TypeError, ValueError):
                changed = 0
            if changed > limit:
                approval_required = True
                reasons.append(f"{changed} changed files exceed limit of {limit} without approval")
        elif act in ("agent-run", "agent_run"):
            pass  # default allow; orgs can extend via custom rules
        else:
            reasons.append(f"unknown action {act!r}: default allow")

        return {"allowed": allowed, "reasons": reasons, "approval_required": approval_required}


__all__ = [
    "DEFAULT_POLICY_NAME",
    "DEFAULT_RULES",
    "PolicyEngine",
    "list_policies",
    "get_policy",
    "create_policy",
    "update_policy",
    "delete_policy",
]
