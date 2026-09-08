"""Safety endpoints: redaction introspection + secret references.

- ``GET /api/v1/org/redaction-check`` returns the redaction *pattern
  count/labels* — safe by construction, no secret material involved.
- ``POST /api/v1/org/secrets`` stores a secret value in ``secrets_refs``
  and returns only ``{ref_id, name}``; the value is never returned by any
  endpoint afterwards.
- Secret *resolution* is server-side only: :func:`resolve_secret` is a
  plain Python helper with no HTTP route, so values never cross the API
  boundary except at creation time (over TLS, authenticated).
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status

from genesis_api import db as dbmod
from genesis_api.security import assert_org_access, get_current_user, resolve_org_id

try:  # repo-root layout (pytest)
    from packages.security import redact as _redact
except Exception:  # server layout
    from security import redact as _redact  # type: ignore

try:  # repo-root layout (pytest)
    from packages.secrets.broker import SecretBroker as _SecretBroker
    from packages.secrets.providers import UnavailableError as _BrokerUnavailable
except Exception:  # server layout
    try:
        from secrets.broker import SecretBroker as _SecretBroker  # type: ignore
        from secrets.providers import UnavailableError as _BrokerUnavailable  # type: ignore
    except Exception:
        _SecretBroker = None  # type: ignore
        _BrokerUnavailable = RuntimeError  # type: ignore[assignment]

router = APIRouter(prefix="/api/v1", tags=["safety"])


def _ensure_secrets_table(conn) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS secrets_refs ("
        " id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT,"
        " name TEXT NOT NULL, provider TEXT NOT NULL DEFAULT 'env',"
        " ref TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,"
        " UNIQUE(org_id, name))")


def resolve_secret(conn: sqlite3.Connection, org_id: str, name: str) -> str | None:
    """Server-side only secret lookup. No HTTP route exposes this."""
    _ensure_secrets_table(conn)
    row = conn.execute(
        "SELECT ref FROM secrets_refs WHERE org_id = ? AND name = ?",
        (org_id, name),
    ).fetchone()
    if row is None:
        return None
    return str(row[0] if not hasattr(row, "keys") else row["ref"])


@router.get("/org/redaction-check")
def redaction_check(org_id: str | None = Query(default=None),
                    user: dict = Depends(get_current_user)):
    """Return the redaction pattern inventory (labels + count only — safe)."""
    scope = resolve_org_id(user, org_id)
    return {"org_id": scope,
            "pattern_count": len(_redact.SECRET_PATTERNS),
            "patterns": sorted(_redact.SECRET_PATTERNS)}


@router.post("/org/secrets", status_code=status.HTTP_201_CREATED)
def store_secret(payload: dict = Body(default_factory=dict),
                 user: dict = Depends(get_current_user)):
    """Store a secret value; returns only ``{ref_id, name}`` (never the value)."""
    name = str(payload.get("name") or "").strip()[:200]
    value = payload.get("value")
    if not name:
        raise HTTPException(status_code=422, detail={"code": "name_required",
                                                     "message": "Secret name is required"})
    if not isinstance(value, str) or not value:
        raise HTTPException(status_code=422, detail={"code": "value_required",
                                                     "message": "Secret value is required"})
    org_id = resolve_org_id(user, payload.get("org_id"))
    provider = str(payload.get("provider") or "env")[:60]
    project_id = payload.get("project_id")
    with dbmod.get_db() as conn:
        _ensure_secrets_table(conn)
        if project_id:
            row = conn.execute("SELECT org_id FROM projects WHERE id = ?",
                               (str(project_id),)).fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail={
                    "code": "not_found", "message": "Project not found"})
            assert_org_access(user, str(row["org_id"] if not hasattr(row, "keys")
                                        else row["org_id"]))
            if str(row["org_id"] if not hasattr(row, "keys") else row["org_id"]) != org_id:
                raise HTTPException(status_code=403, detail={
                    "code": "forbidden", "message": "Project is not in this organization"})
        now = dbmod.now_iso()
        existing = conn.execute(
            "SELECT id FROM secrets_refs WHERE org_id = ? AND name = ?",
            (org_id, name)).fetchone()
        if existing:
            ref_id = str(existing["id"])
            conn.execute(
                "UPDATE secrets_refs SET ref = ?, provider = ?, project_id = ?,"
                " updated_at = ? WHERE id = ?",
                (value, provider,
                 str(project_id) if project_id else None, now, ref_id))
        else:
            ref_id = dbmod.gen_id()
            conn.execute(
                "INSERT INTO secrets_refs(id, org_id, project_id, name, provider,"
                " ref, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (ref_id, org_id, str(project_id) if project_id else None,
                 name, provider, value, now, now))
        # Audit WITHOUT the value: only name + ref id are recorded.
        conn.execute(
            "INSERT INTO audit_logs(id, org_id, actor_id, action, entity, entity_id,"
            " meta_json, request_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (dbmod.gen_id(), org_id, str(user["id"]), "secret.store",
             "secret", ref_id,
             json.dumps({"name": name, "provider": provider},
                        separators=(",", ":")),
             "", now),
        )
    return {"ref_id": ref_id, "name": name, "provider": provider}


@router.get("/org/secrets")
def list_secret_refs(org_id: str | None = Query(default=None),
                     user: dict = Depends(get_current_user)):
    """List secret *references* (ids + names only — values never leave the vault)."""
    scope = resolve_org_id(user, org_id)
    with dbmod.get_db() as conn:
        _ensure_secrets_table(conn)
        rows = conn.execute(
            "SELECT id, org_id, name, provider, created_at, updated_at"
            " FROM secrets_refs WHERE org_id = ? ORDER BY name ASC",
            (scope,)).fetchall()
        items = [
            {"ref_id": r["id"], "name": r["name"], "provider": r["provider"],
             "created_at": r["created_at"] or "", "updated_at": r["updated_at"] or ""}
            for r in rows
        ]
    return {"org_id": scope, "items": items}


# ---------------------------------------------------------------------------
# v0.4 C2: secret grants (ADDITIVE — existing /org/secrets routes untouched).
#
# Grants bind a name to a provider; values are resolved server-side via the
# SecretBroker and stored only in ``secrets_refs``. No endpoint here ever
# returns a secret value — list/meta/rotate/revoke expose metadata only.
# ---------------------------------------------------------------------------

def _require_broker() -> None:
    if _SecretBroker is None:
        raise HTTPException(status_code=503, detail={
            "code": "unavailable", "message": "Secret broker is not available"})


def _broker_error(exc: Exception) -> HTTPException:
    if isinstance(exc, KeyError):
        return HTTPException(status_code=404, detail={
            "code": "not_found", "message": "Secret grant not found"})
    if isinstance(exc, ValueError):
        return HTTPException(status_code=422, detail={
            "code": "invalid", "message": str(exc)[:300]})
    if isinstance(exc, _BrokerUnavailable):
        try:
            msg = _redact.sanitize_error(str(exc))
        except Exception:
            msg = "Secret provider unavailable"
        return HTTPException(status_code=503, detail={
            "code": "provider_unavailable", "message": msg[:300]})
    try:
        msg = _redact.sanitize_error(str(exc))
    except Exception:
        msg = "Secret broker error"
    return HTTPException(status_code=500, detail={
        "code": "broker_error", "message": msg[:300]})


@router.post("/org/grants", status_code=status.HTTP_201_CREATED)
def create_grant(payload: dict = Body(default_factory=dict),
                 user: dict = Depends(get_current_user)):
    """Grant ``name`` via ``provider``; returns metadata only (never values)."""
    _require_broker()
    name = str(payload.get("name") or "").strip()[:200]
    if not name:
        raise HTTPException(status_code=422, detail={"code": "name_required",
                                                     "message": "Grant name is required"})
    provider = str(payload.get("provider") or "env")[:60]
    scopes = payload.get("scopes") or {}
    ttl_s = payload.get("ttl_s")
    try:
        ttl = int(ttl_s) if ttl_s is not None else None
    except (TypeError, ValueError):
        raise HTTPException(status_code=422, detail={"code": "invalid_ttl",
                                                     "message": "ttl_s must be an integer"})
    org_id = resolve_org_id(user, payload.get("org_id"))
    with dbmod.get_db() as conn:
        broker = _SecretBroker(conn, org_id, actor=str(user["id"]))
        try:
            grant = broker.grant(name, provider=provider, scopes=scopes, ttl_s=ttl)
        except Exception as exc:
            raise _broker_error(exc)
    return {"org_id": org_id, "grant": grant}


@router.get("/org/grants")
def list_grants(org_id: str | None = Query(default=None),
                user: dict = Depends(get_current_user)):
    """List live grant metadata for the org (expiry/scopes — never values)."""
    _require_broker()
    scope = resolve_org_id(user, org_id)
    with dbmod.get_db() as conn:
        broker = _SecretBroker(conn, scope, actor=str(user["id"]))
        items = broker.list_grants()
    return {"org_id": scope, "items": items}


@router.get("/org/grants/{name}/meta")
def grant_meta(name: str, org_id: str | None = Query(default=None),
               user: dict = Depends(get_current_user)):
    """Grant metadata (expiry/scopes/provider — never the value)."""
    _require_broker()
    scope = resolve_org_id(user, org_id)
    with dbmod.get_db() as conn:
        broker = _SecretBroker(conn, scope, actor=str(user["id"]))
        try:
            meta = broker.meta(str(name))
        except Exception as exc:
            raise _broker_error(exc)
    return {"org_id": scope, "meta": meta}


@router.post("/org/grants/{name}/rotate")
def rotate_grant(name: str, payload: dict = Body(default_factory=dict),
                 user: dict = Depends(get_current_user)):
    """Rotate a grant where the provider supports it; returns new ref only."""
    _require_broker()
    org_id = resolve_org_id(user, (payload or {}).get("org_id"))
    with dbmod.get_db() as conn:
        broker = _SecretBroker(conn, org_id, actor=str(user["id"]))
        try:
            result = broker.rotate(str(name))
        except Exception as exc:
            raise _broker_error(exc)
    return {"org_id": org_id, "rotation": result}


@router.post("/org/grants/{name}/revoke")
def revoke_grant(name: str, payload: dict = Body(default_factory=dict),
                 user: dict = Depends(get_current_user)):
    """Revoke a grant (row deleted + tombstone audit with metadata only)."""
    _require_broker()
    org_id = resolve_org_id(user, (payload or {}).get("org_id"))
    with dbmod.get_db() as conn:
        broker = _SecretBroker(conn, org_id, actor=str(user["id"]))
        try:
            result = broker.revoke(str(name))
        except Exception as exc:
            raise _broker_error(exc)
    return {"org_id": org_id, "revocation": result}
