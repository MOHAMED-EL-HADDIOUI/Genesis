"""Secret broker (v0.4 workstream C2 — SECRET BROKER).

:class:`SecretBroker` binds an ``org_id`` to a sqlite connection:

- :meth:`grant` resolves a value via a :class:`SecretProvider`, stores the
  **value** only in ``secrets_refs.ref`` and **metadata only** in
  ``secret_grants`` (name/provider/scopes/expiry).
- :meth:`inject` / :meth:`inject_for_runtime` hand short-lived values to the
  runtime as a plain ``{ENV_NAME: value}`` dict (held in the returned dict
  only, never logged). Requires ``policy_ok=True`` or raises
  :class:`SecretDenyError`.
- :meth:`redact_all` scrubs both known grant values and generic secret
  shapes (via ``packages.security.redact``).
- Every lookup/grant/inject-denied/inject/rotate/revoke/expire is audited
  with metadata only — values never enter ``audit_logs`` (each payload is
  passed through ``sanitize_event`` before insert).
"""

from __future__ import annotations

import json
import secrets as _secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

try:  # repo-root layout (pytest / packages on sys.path)
    from packages.secrets.providers import (
        SecretDenyError,
        SecretProvider,
        UnavailableError,
        build_provider,
    )
except ImportError:  # server layout (packages dir on sys.path)
    from secrets.providers import (  # type: ignore[no-redef]
        SecretDenyError,
        SecretProvider,
        UnavailableError,
        build_provider,
    )

try:
    from packages.security import redact as _redact
except ImportError:
    try:
        from security import redact as _redact  # type: ignore[no-redef]
    except ImportError:
        _redact = None  # type: ignore[assignment]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _gen_id() -> str:
    return uuid.uuid4().hex


def _parse_dt(raw: str) -> datetime | None:
    try:
        if not raw:
            return None
        return datetime.fromisoformat(str(raw))
    except ValueError:
        return None


class SecretBroker:
    """Tenant-scoped broker over ``secret_grants`` + ``secrets_refs``."""

    def __init__(self, conn, org_id: str,
                 providers: dict[str, SecretProvider] | None = None,
                 actor: str = "system") -> None:
        self.conn = conn
        self.org_id = str(org_id or "")
        self.actor = str(actor or "system")
        self.providers: dict[str, SecretProvider] = dict(providers or {})
        self._ensure_tables()

    # -- schema -----------------------------------------------------------
    def _ensure_tables(self) -> None:
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS secrets_refs ("
            " id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT,"
            " name TEXT NOT NULL, provider TEXT NOT NULL DEFAULT 'env',"
            " ref TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,"
            " UNIQUE(org_id, name))")
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS secret_grants ("
            " id TEXT PRIMARY KEY, org_id TEXT NOT NULL,"
            " name TEXT NOT NULL DEFAULT '', provider TEXT NOT NULL DEFAULT 'env',"
            " ref TEXT NOT NULL DEFAULT '', scopes_json TEXT NOT NULL DEFAULT '{}',"
            " expires_at TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL,"
            " rotated_at TEXT NOT NULL DEFAULT '')")
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS audit_logs ("
            " id TEXT PRIMARY KEY, org_id TEXT NOT NULL DEFAULT '',"
            " actor_id TEXT NOT NULL DEFAULT '', action TEXT NOT NULL,"
            " entity TEXT NOT NULL DEFAULT '', entity_id TEXT NOT NULL DEFAULT '',"
            " meta_json TEXT NOT NULL DEFAULT '{}', request_id TEXT NOT NULL DEFAULT '',"
            " created_at TEXT NOT NULL)")
        try:
            self.conn.commit()
        except Exception:
            pass

    # -- provider registry -------------------------------------------------
    def _provider(self, kind: str) -> SecretProvider:
        key = str(kind or "env").lower()
        existing = self.providers.get(key)
        if existing is not None:
            return existing
        provider = build_provider(key)
        self.providers[key] = provider
        return provider

    # -- audit (metadata only; values never recorded) -----------------------
    def _audit(self, action: str, entity_id: str, meta: dict[str, Any]) -> None:
        safe = dict(meta or {})
        if _redact is not None:
            try:
                safe = _redact.sanitize_event(safe)
            except Exception:
                safe = {k: ("[STRIPPED]" if isinstance(v, str) and len(v) > 200 else v)
                        for k, v in safe.items()}
        # Fail-closed: refuse to persist anything shaped like a secret.
        if _redact is not None:
            try:
                _redact.assert_no_secrets({k: v for k, v in safe.items()
                                           if isinstance(v, str)})
            except ValueError:
                safe = {k: "[REDACTED]" for k in safe}
        try:
            self.conn.execute(
                "INSERT INTO audit_logs(id, org_id, actor_id, action, entity,"
                " entity_id, meta_json, request_id, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, '', ?)",
                (_gen_id(), self.org_id, self.actor, action, "secret_grant",
                 str(entity_id),
                 json.dumps(safe, separators=(",", ":"), default=str), _now()))
            self.conn.commit()
        except Exception:
            pass

    # -- grants --------------------------------------------------------------
    def grant(self, name: str, provider: str = "env",
              scopes: dict[str, Any] | list | None = None,
              ttl_s: int | None = None) -> dict[str, Any]:
        """Resolve ``name`` via ``provider`` and persist value + metadata."""
        clean = str(name or "").strip()[:200]
        if not clean:
            raise ValueError("grant name is required")
        kind = str(provider or "env").lower()
        prov = self._provider(kind)
        try:
            value = prov.get(clean)
        except UnavailableError:
            raise
        except Exception as exc:
            raise UnavailableError(f"provider {kind!r} get failed: {exc}") from exc
        if not isinstance(value, str) or not value:
            raise UnavailableError(f"provider {kind!r} returned no value for {clean!r}")
        scopes_obj = scopes if isinstance(scopes, dict) else {"scopes": list(scopes or [])}
        now = _now()
        expires_at = ""
        if ttl_s:
            expires_at = (datetime.now(timezone.utc)
                          + timedelta(seconds=int(ttl_s))).isoformat(timespec="seconds")
        # Value -> secrets_refs (upsert on org+name).
        existing = self.conn.execute(
            "SELECT id FROM secrets_refs WHERE org_id = ? AND name = ?",
            (self.org_id, clean)).fetchone()
        if existing:
            ref_id = str(existing[0])
            self.conn.execute(
                "UPDATE secrets_refs SET ref = ?, provider = ?, updated_at = ?"
                " WHERE id = ?", (value, kind, now, ref_id))
        else:
            ref_id = _gen_id()
            self.conn.execute(
                "INSERT INTO secrets_refs(id, org_id, project_id, name, provider,"
                " ref, created_at, updated_at) VALUES (?, ?, NULL, ?, ?, ?, ?, ?)",
                (ref_id, self.org_id, clean, kind, value, now, now))
        # Metadata only -> secret_grants (one live row per org+name).
        self.conn.execute("DELETE FROM secret_grants WHERE org_id = ? AND name = ?",
                          (self.org_id, clean))
        grant_id = _gen_id()
        self.conn.execute(
            "INSERT INTO secret_grants(id, org_id, name, provider, ref,"
            " scopes_json, expires_at, created_at, rotated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, '')",
            (grant_id, self.org_id, clean, kind, ref_id,
             json.dumps(scopes_obj, separators=(",", ":"), default=str),
             expires_at, now))
        self.conn.commit()
        self._audit("secret.grant", grant_id,
                    {"name": clean, "provider": kind, "expires_at": expires_at,
                     "scopes": scopes_obj})
        return {"grant_id": grant_id, "name": clean, "provider": kind,
                "expires_at": expires_at, "scopes": scopes_obj}

    def _live_grant(self, name: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT id, name, provider, ref, scopes_json, expires_at, created_at, rotated_at"
            " FROM secret_grants WHERE org_id = ? AND name = ?",
            (self.org_id, str(name))).fetchone()
        if row is None:
            return None
        grant = {"id": str(row[0]), "name": str(row[1]), "provider": str(row[2]),
                 "ref": str(row[3]), "scopes_json": str(row[4] or "{}"),
                 "expires_at": str(row[5] or ""), "created_at": str(row[6] or ""),
                 "rotated_at": str(row[7] or "")}
        if grant["expires_at"]:
            exp = _parse_dt(grant["expires_at"])
            now = datetime.now(timezone.utc)
            if exp is not None and exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if exp is not None and exp <= now:
                return None  # expired -> treated as absent
        return grant

    def _value_for(self, name: str) -> str | None:
        row = self.conn.execute(
            "SELECT ref FROM secrets_refs WHERE org_id = ? AND name = ?",
            (self.org_id, str(name))).fetchone()
        return str(row[0]) if row is not None else None

    # -- injection -------------------------------------------------------------
    def inject(self, names: list[str],
               context: dict[str, Any] | None = None) -> dict[str, str]:
        """Return ``{ENV_NAME: value}`` for granted ``names``.

        Requires ``context["policy_ok]`` truthy, else raises
        :class:`SecretDenyError` and audits ``secret.inject_denied``.
        Values live only in the returned dict — never logged/audited.
        """
        ctx = dict(context or {})
        agent = str(ctx.get("agent") or self.actor)
        task = str(ctx.get("task") or "")
        if not ctx.get("policy_ok"):
            self._audit("secret.inject_denied", ",".join(names or []),
                        {"agent": agent, "task": task, "reason": "policy_not_ok",
                         "names": [str(n) for n in (names or [])]})
            raise SecretDenyError("secret injection denied: policy_ok is not True")
        out: dict[str, str] = {}
        for raw in (names or []):
            grant = self._live_grant(str(raw))
            if grant is None:
                self._audit("secret.inject_denied", str(raw),
                            {"agent": agent, "task": task,
                             "reason": "no_live_grant", "name": str(raw)})
                raise KeyError(f"no live grant for secret {raw!r}")
            value = self._value_for(str(raw))
            if value is None:
                self._audit("secret.inject_denied", str(raw),
                            {"agent": agent, "task": task,
                             "reason": "no_value", "name": str(raw)})
                raise KeyError(f"no stored value for secret {raw!r}")
            out[str(raw).upper()] = value
        self._audit("secret.inject", ",".join(sorted(out)),
                    {"agent": agent, "task": task,
                     "names": sorted(str(n).upper() for n in out)})
        return out

    def inject_for_runtime(self, spec_secrets: list[str | dict[str, Any]],
                           policy_ok: bool = False,
                           context: dict[str, Any] | None = None) -> dict[str, str]:
        """Runtime injection hook (consumed by the C1 cloud-runtime workstream).

        ``spec_secrets`` items are either plain grant names (``"DB_PASSWORD"``
        → env key ``"DB_PASSWORD"``) or mappings ``{"name": <grant>,
        "env": <ENV_KEY>}``. ``policy_ok`` must be True (policy-engine
        decision); otherwise :class:`SecretDenyError` is raised and the
        denial is audited. C1 calls this — or ignores it — without edits
        on this side; the signature is frozen here.
        """
        ctx = dict(context or {})
        ctx["policy_ok"] = bool(policy_ok)
        env_names: list[str] = []
        rename: dict[str, str] = {}
        for item in (spec_secrets or []):
            if isinstance(item, str):
                env_names.append(item.upper())
                rename[item.upper()] = item.upper()
            elif isinstance(item, dict):
                grant_name = str(item.get("name") or "").strip()
                env_key = str(item.get("env") or grant_name.upper()).strip()
                if grant_name:
                    env_names.append(grant_name)
                    rename[grant_name.upper()] = env_key or grant_name.upper()
        # Resolve by grant name (case-insensitive match to stored grant).
        resolved: dict[str, str] = {}
        for grant_name in env_names:
            target = self._live_grant(grant_name) or self._live_grant(grant_name.lower())
            if target is None:
                # Fall back to exact stored-name scan for mixed case.
                target = None
                for row in self.conn.execute(
                        "SELECT name FROM secret_grants WHERE org_id = ?",
                        (self.org_id,)).fetchall():
                    if str(row[0]).upper() == grant_name.upper():
                        target = self._live_grant(str(row[0]))
                        break
            if target is None:
                self._audit("secret.inject_denied", grant_name,
                            {"agent": str(ctx.get("agent") or self.actor),
                             "reason": "no_live_grant", "name": grant_name})
                raise KeyError(f"no live grant for secret {grant_name!r}")
            value = self._value_for(target["name"])
            if value is None:
                raise KeyError(f"no stored value for secret {grant_name!r}")
            resolved[rename.get(grant_name.upper(), grant_name.upper())] = value
        if not ctx.get("policy_ok"):
            self._audit("secret.inject_denied", ",".join(sorted(resolved)),
                        {"agent": str(ctx.get("agent") or self.actor),
                         "reason": "policy_not_ok"})
            raise SecretDenyError("secret injection denied: policy_ok is not True")
        self._audit("secret.inject", ",".join(sorted(resolved)),
                    {"agent": str(ctx.get("agent") or self.actor),
                     "task": str(ctx.get("task") or ""),
                     "names": sorted(resolved)})
        return resolved

    # -- metadata / rotation / expiry --------------------------------------------
    def meta(self, name: str) -> dict[str, Any]:
        """Grant metadata (expiry/scopes/provider) — never the value."""
        grant = self._live_grant(str(name))
        if grant is None:
            raise KeyError(f"no live grant for secret {name!r}")
        try:
            scopes = json.loads(grant["scopes_json"] or "{}")
        except (json.JSONDecodeError, TypeError):
            scopes = {}
        return {"name": grant["name"], "provider": grant["provider"],
                "expires_at": grant["expires_at"], "created_at": grant["created_at"],
                "rotated_at": grant["rotated_at"], "scopes": scopes}

    def list_grants(self) -> list[dict[str, Any]]:
        """All live (non-expired) grants for this org — metadata only."""
        rows = self.conn.execute(
            "SELECT name, provider, expires_at, created_at, rotated_at, scopes_json"
            " FROM secret_grants WHERE org_id = ? ORDER BY name ASC",
            (self.org_id,)).fetchall()
        items: list[dict[str, Any]] = []
        for row in rows:
            grant = self._live_grant(str(row[0]))
            if grant is None:
                continue
            try:
                scopes = json.loads(grant["scopes_json"] or "{}")
            except (json.JSONDecodeError, TypeError):
                scopes = {}
            items.append({"name": grant["name"], "provider": grant["provider"],
                          "expires_at": grant["expires_at"],
                          "created_at": grant["created_at"],
                          "rotated_at": grant["rotated_at"], "scopes": scopes})
        return items

    def rotate(self, name: str) -> dict[str, Any]:
        """Rotate ``name`` where the provider supports it; audit; never log values."""
        grant = self._live_grant(str(name))
        if grant is None:
            raise KeyError(f"no live grant for secret {name!r}")
        prov = self._provider(grant["provider"])
        caps = {}
        try:
            caps = prov.capabilities()
        except Exception:
            caps = {}
        if not caps.get("rotation"):
            raise UnavailableError(
                f"provider {grant['provider']!r} does not support rotation")
        try:
            new_ref = prov.rotate(grant["name"])
        except UnavailableError:
            raise
        except Exception as exc:
            raise UnavailableError(f"rotation failed: {exc}") from exc
        # Refresh the stored value from the provider (rotate returns a ref,
        # not the value itself — re-read so secrets_refs holds fresh material).
        try:
            fresh_value = prov.get(grant["name"])
        except Exception:
            fresh_value = None
        now = _now()
        if fresh_value:
            self.conn.execute(
                "UPDATE secrets_refs SET ref = ?, updated_at = ?"
                " WHERE org_id = ? AND name = ?",
                (fresh_value, now, self.org_id, grant["name"]))
        self.conn.execute(
            "UPDATE secret_grants SET ref = ?, rotated_at = ?"
            " WHERE id = ?", (str(new_ref or ""), now, grant["id"]))
        self.conn.commit()
        self._audit("secret.rotate", grant["id"],
                    {"name": grant["name"], "provider": grant["provider"],
                     "new_ref": str(new_ref or "")})
        return {"name": grant["name"], "provider": grant["provider"],
                "ref": str(new_ref or ""), "rotated_at": now,
                "value_changed": bool(fresh_value)}

    def revoke(self, name: str) -> dict[str, Any]:
        """Delete the grant (tombstone audit, metadata only)."""
        grant = self._live_grant(str(name))
        if grant is None:
            # Also allow revoking an already-expired row (tombstone anyway).
            row = self.conn.execute(
                "SELECT id, provider FROM secret_grants WHERE org_id = ? AND name = ?",
                (self.org_id, str(name))).fetchone()
            if row is None:
                raise KeyError(f"no grant for secret {name!r}")
            grant = {"id": str(row[0]), "name": str(name), "provider": str(row[1])}
        self.conn.execute("DELETE FROM secret_grants WHERE id = ?", (grant["id"],))
        self.conn.commit()
        self._audit("secret.revoke", grant["id"],
                    {"name": grant["name"], "provider": grant.get("provider", ""),
                     "tombstone": True})
        return {"name": grant["name"], "revoked": True}

    def expire_sweep(self) -> list[str]:
        """Delete TTL-expired grants; audit each; return expired names."""
        expired: list[str] = []
        rows = self.conn.execute(
            "SELECT id, name FROM secret_grants WHERE org_id = ? AND expires_at <> ''",
            (self.org_id,)).fetchall()
        now = datetime.now(timezone.utc)
        for row in rows:
            gid, gname = str(row[0]), str(row[1])
            exp_row = self.conn.execute(
                "SELECT expires_at FROM secret_grants WHERE id = ?", (gid,)).fetchone()
            exp = _parse_dt(str(exp_row[0] or "") if exp_row else "")
            if exp is not None and exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if exp is not None and exp <= now:
                self.conn.execute("DELETE FROM secret_grants WHERE id = ?", (gid,))
                expired.append(gname)
                self._audit("secret.expired", gid,
                            {"name": gname, "tombstone": True})
        if expired:
            self.conn.commit()
        return sorted(expired)

    # -- redaction ---------------------------------------------------------------
    def redact_all(self, text: str) -> tuple[str, int]:
        """Scrub known grant values + generic secret shapes from ``text``.

        Returns ``(clean, count)``. Exact-value scrubbing runs first (each
        stored value for this org is replaced with ``[REDACTED:broker]``),
        then :mod:`packages.security.redact` pattern scrubbing.
        """
        clean = str(text or "")
        count = 0
        try:
            rows = self.conn.execute(
                "SELECT ref FROM secrets_refs WHERE org_id = ?", (self.org_id,)).fetchall()
            values = sorted({str(r[0]) for r in rows if r and str(r[0])}, key=len, reverse=True)
        except Exception:
            values = []
        for secret_value in values:
            if len(secret_value) < 3:
                continue
            hits = clean.count(secret_value)
            if hits:
                clean = clean.replace(secret_value, "[REDACTED:broker]")
                count += hits
        if _redact is not None:
            try:
                clean2, n2 = _redact.redact(clean)
                return clean2, count + n2
            except Exception:
                pass
        return clean, count


__all__ = ["SecretBroker", "SecretDenyError", "UnavailableError"]
