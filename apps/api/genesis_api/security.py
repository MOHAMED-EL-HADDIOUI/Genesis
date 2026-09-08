"""Authentication, password hashing, tokens, and tenant scoping.

- Passwords: PBKDF2-HMAC-SHA256 with a per-user random salt.
- Tokens: HS256 JWTs via ``python-jose`` (``jose.jwt``).
- API keys: random URL-safe secrets, SHA-256 hashed at rest.
- Multi-tenancy: every project-scoped row carries ``org_id``; helpers
  below resolve which orgs a user belongs to and enforce membership.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Optional

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt

bearer_scheme = HTTPBearer(auto_error=False)


# ---------------------------------------------------------------------------
# Password hashing (PBKDF2, stdlib only)
# ---------------------------------------------------------------------------

def _default_iters() -> int:
    try:
        from genesis_api.config import get_settings
        return max(60000, int(get_settings().password_hash_iters))
    except Exception:
        return 260000


def hash_password(password: str, iters: int | None = None) -> str:
    """Hash ``password`` as ``pbkdf2$<iters>$<salt_hex>$<hash_hex>``."""
    if not password or len(password) < 8:
        raise ValueError("password must be at least 8 characters")
    n = iters or _default_iters()
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, n)
    return f"pbkdf2${n}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """Verify ``password`` against a stored ``hash_password`` value."""
    try:
        algo, iters_s, salt_hex, hash_hex = str(stored).split("$")
        if algo != "pbkdf2":
            return False
        n = int(iters_s)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, n)
        return hmac.compare_digest(dk, expected)
    except Exception:
        return False


# ---------------------------------------------------------------------------
# JWT access tokens
# ---------------------------------------------------------------------------

def _jwt_settings() -> tuple[str, str, int]:
    from genesis_api.config import get_settings

    s = get_settings()
    return s.secret_key, s.jwt_algorithm, int(s.access_token_expire_minutes)


def create_access_token(
    subject: str,
    extra: dict[str, Any] | None = None,
    expires_minutes: int | None = None,
) -> str:
    """Create a signed HS256 JWT with ``sub`` = user id."""
    secret, algorithm, default_exp = _jwt_settings()
    lifetime = timedelta(minutes=expires_minutes if expires_minutes is not None else default_exp)
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": str(subject),
        "iat": int(now.timestamp()),
        "exp": int((now + lifetime).timestamp()),
    }
    if extra:
        for k, v in extra.items():
            if k not in ("sub", "iat", "exp"):
                payload[k] = v
    return jwt.encode(payload, secret, algorithm=algorithm)


def verify_token(token: str) -> dict[str, Any]:
    """Decode and validate ``token``; raises ValueError when invalid."""
    secret, algorithm, _ = _jwt_settings()
    try:
        payload = jwt.decode(token, secret, algorithms=[algorithm])
    except JWTError as exc:
        raise ValueError(f"invalid token: {exc}") from exc
    if not payload.get("sub"):
        raise ValueError("token has no subject")
    return dict(payload)


# ---------------------------------------------------------------------------
# API keys
# ---------------------------------------------------------------------------

def generate_api_key() -> tuple[str, str]:
    """Return ``(plain_key, key_hash)``; only the hash is persisted."""
    plain = "gk_" + secrets.token_urlsafe(32)
    return plain, hashlib.sha256(plain.encode("utf-8")).hexdigest()


def hash_api_key(plain: str) -> str:
    """Hash a presented API key for comparison with the stored hash."""
    return hashlib.sha256(plain.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Sanitization
# ---------------------------------------------------------------------------

_SENSITIVE_KEYS = {"password_hash", "api_key_hash"}

def sanitize_user(user: Mapping[str, Any] | Any) -> dict[str, Any]:
    """Strip secret fields from a user row/mapping before serialization."""
    if user is None:
        return {}
    if hasattr(user, "keys"):
        try:
            data = {k: user[k] for k in user.keys()}  # sqlite3.Row compatible
        except Exception:
            data = dict(user)  # type: ignore[arg-type]
    elif isinstance(user, dict):
        data = dict(user)
    else:
        data = dict(user)  # type: ignore[arg-type]
    for key in _SENSITIVE_KEYS:
        data.pop(key, None)
    return data


# ---------------------------------------------------------------------------
# DB-backed auth dependencies
# ---------------------------------------------------------------------------

def _unauthorized(detail: str = "Not authenticated") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"code": "unauthorized", "message": detail},
    )


def _forbidden(detail: str = "Forbidden") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={"code": "forbidden", "message": detail},
    )


def _lookup_user_by_id(user_id: str) -> dict[str, Any] | None:
    from genesis_api import db as dbmod

    with dbmod.get_db() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return dbmod.row_to_dict(row) if row else None


def _lookup_user_by_api_hash(key_hash: str) -> dict[str, Any] | None:
    from genesis_api import db as dbmod

    with dbmod.get_db() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE api_key_hash = ?", (key_hash,)
        ).fetchone()
        return dbmod.row_to_dict(row) if row else None


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
) -> dict[str, Any]:
    """Resolve the bearer token (JWT or ``gk_`` API key) to a user dict."""
    if credentials is None or not credentials.credentials:
        raise _unauthorized()
    presented = credentials.credentials.strip()
    # API-key path first (prefix is cheap to check).
    if presented.startswith("gk_"):
        user = _lookup_user_by_api_hash(hash_api_key(presented))
        if user and int(user.get("is_active", 1)) == 1:
            return user
        raise _unauthorized("Invalid API key")
    # JWT path.
    try:
        payload = verify_token(presented)
    except ValueError as exc:
        raise _unauthorized(str(exc)) from exc
    user = _lookup_user_by_id(str(payload["sub"]))
    if user is None or int(user.get("is_active", 1)) != 1:
        raise _unauthorized("User not found or inactive")
    return user


def require_role(*allowed: str):
    """Dependency factory enforcing that the caller has one of ``allowed``."""

    def _check(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
        role = str(user.get("role", "member"))
        if role == "admin":
            return user
        if role in allowed:
            return user
        raise _forbidden(f"Requires role one of {list(allowed)}")

    return _check


# ---------------------------------------------------------------------------
# Tenant scoping
# ---------------------------------------------------------------------------

def get_user_org_ids(user_id: str) -> list[str]:
    """Return all org ids ``user_id`` belongs to (direct + memberships)."""
    from genesis_api import db as dbmod

    orgs: list[str] = []
    with dbmod.get_db() as conn:
        direct = conn.execute(
            "SELECT org_id FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if direct and direct["org_id"]:
            orgs.append(str(direct["org_id"]))
        rows = conn.execute(
            "SELECT org_id FROM org_members WHERE user_id = ?", (user_id,)
        ).fetchall()
        for r in rows:
            if r["org_id"] and str(r["org_id"]) not in orgs:
                orgs.append(str(r["org_id"]))
    return orgs


def assert_org_access(user: Mapping[str, Any], org_id: str) -> str:
    """Raise 403 unless ``user`` is a member of ``org_id`` (admins bypass)."""
    if str(user.get("role", "member")) == "admin":
        return str(org_id)
    allowed = get_user_org_ids(str(user.get("id", "")))
    if str(org_id) not in allowed:
        raise _forbidden("Not a member of this organization")
    return str(org_id)


def resolve_org_id(user: Mapping[str, Any], org_id: str | None) -> str:
    """Resolve an optional ``org_id`` param to the caller's single org.

    When ``org_id`` is omitted the caller must belong to exactly one org;
    otherwise a 400 is raised asking them to pick one explicitly.
    """
    if org_id:
        return assert_org_access(user, str(org_id))
    if str(user.get("role", "member")) == "admin":
        # Admins must scope explicitly when no direct org exists.
        direct = user.get("org_id")
        if direct:
            return str(direct)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "org_required", "message": "org_id is required"},
        )
    allowed = get_user_org_ids(str(user.get("id", "")))
    if len(allowed) == 1:
        return allowed[0]
    if not allowed:
        raise _forbidden("User belongs to no organization")
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail={"code": "org_required", "message": "org_id is required"},
    )
