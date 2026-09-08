"""Authentication routes: register, login, me, API keys.

Rate limiting is best-effort and in-memory (per-process, per-IP sliding
window). It never breaks auth when clocks skew; it just sheds load.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict

from genesis_api import db as dbmod
from genesis_api.config import get_settings
from genesis_api.schemas import LoginIn, RegisterIn, TokenOut, UserOut
from genesis_api.security import get_current_user

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

_hits: dict[str, list[float]] = defaultdict(list)


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client is not None:
        return str(request.client.host)
    return "unknown"


def _check_rate_limit(request: Request, limit_per_minute: int, scope: str) -> None:
    """Best-effort sliding-window limiter; raises 429 when exceeded."""
    try:
        limit = max(1, int(limit_per_minute))
    except (TypeError, ValueError):
        return
    key = f"{scope}:{_client_ip(request)}"
    now = time.monotonic()
    window = [t for t in _hits[key] if now - t < 60.0]
    if len(window) >= limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"code": "rate_limited", "message": "Too many requests, slow down"},
        )
    window.append(now)
    _hits[key] = window


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")
    return slug or "org"


def _unique_slug(conn, base: str) -> str:
    slug = _slugify(base)[:60]
    candidate = slug
    i = 2
    while conn.execute("SELECT 1 FROM orgs WHERE slug = ?", (candidate,)).fetchone():
        suffix = f"-{i}"
        candidate = (slug[: 60 - len(suffix)] + suffix) if slug else f"org{suffix}"
        i += 1
    return candidate


def _user_out(row: dict) -> dict:
    return {
        "id": row["id"],
        "email": row["email"],
        "display_name": row.get("display_name") or "",
        "role": row.get("role") or "member",
        "org_id": row.get("org_id"),
        "is_active": bool(int(row.get("is_active", 1))),
    }


@router.post("/register", response_model=TokenOut, status_code=status.HTTP_201_CREATED)
def register(body: RegisterIn, request: Request):
    """Create a user plus a personal org (or join via ``org_name`` match)."""
    from genesis_api import events as eventbus
    from genesis_api.security import create_access_token, hash_password

    _check_rate_limit(request, get_settings().rate_limit_login_per_minute, "register")
    email = str(body.email).strip().lower()
    with dbmod.get_db() as conn:
        if conn.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "email_taken", "message": "Email is already registered"},
            )
        now = dbmod.now_iso()
        org_name = body.org_name.strip() or f"{email.split('@')[0]}'s org"
        existing = conn.execute(
            "SELECT * FROM orgs WHERE slug = ?", (_slugify(org_name),)
        ).fetchone()
        if existing:
            org = dbmod.row_to_dict(existing)
        else:
            org_id = dbmod.gen_id()
            slug = _unique_slug(conn, org_name)
            conn.execute(
                "INSERT INTO orgs(id, name, slug, plan, created_at, updated_at)"
                " VALUES (?, ?, ?, 'free', ?, ?)",
                (org_id, org_name, slug, now, now),
            )
            org = {"id": org_id, "name": org_name, "slug": slug}
            conn.execute(
                "INSERT OR IGNORE INTO budgets(id, org_id, project_id, period,"
                " limit_usd, spent_usd, created_at, updated_at)"
                " VALUES (?, ?, '', ?, ?, 0, ?, ?)",
                (
                    dbmod.gen_id(),
                    org_id,
                    get_settings().budget_default_period,
                    get_settings().budget_default_limit_usd,
                    now,
                    now,
                ),
            )
        user_id = dbmod.gen_id()
        conn.execute(
            "INSERT INTO users(id, org_id, email, password_hash, display_name,"
            " role, is_active, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, 'member', 1, ?, ?)",
            (
                user_id,
                org["id"],
                email,
                hash_password(body.password),
                body.display_name.strip(),
                now,
                now,
            ),
        )
        conn.execute(
            "INSERT OR IGNORE INTO org_members(id, org_id, user_id, role, created_at)"
            " VALUES (?, ?, ?, 'owner', ?)",
            (dbmod.gen_id(), org["id"], user_id, now),
        )
        conn.execute(
            "INSERT INTO audit_logs(id, org_id, actor_id, action, entity, entity_id,"
            " meta_json, request_id, created_at) VALUES (?, ?, ?, ?, ?, ?, '{}', ?, ?)",
            (
                dbmod.gen_id(),
                org["id"],
                user_id,
                "auth.register",
                "user",
                user_id,
                request.headers.get("x-request-id", ""),
                now,
            ),
        )
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        user = dbmod.row_to_dict(row)
    token = create_access_token(user_id, {"org_id": org["id"], "role": user["role"]})
    eventbus.publish(org["id"], "user.registered", {"user_id": user_id})
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": _user_out(user),
        "org": {"id": org["id"], "name": org.get("name", ""), "slug": org.get("slug", "")},
    }


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, request: Request):
    """Verify credentials and return a JWT."""
    from genesis_api.security import create_access_token, verify_password

    _check_rate_limit(request, get_settings().rate_limit_login_per_minute, "login")
    email = str(body.email).strip().lower()
    with dbmod.get_db() as conn:
        row = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"code": "invalid_credentials", "message": "Invalid email or password"},
            )
        user = dbmod.row_to_dict(row)
    if int(user.get("is_active", 1)) != 1:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "inactive", "message": "Account is disabled"},
        )
    if not verify_password(body.password, str(user.get("password_hash", ""))):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "invalid_credentials", "message": "Invalid email or password"},
        )
    token = create_access_token(
        str(user["id"]), {"org_id": user.get("org_id"), "role": user.get("role")}
    )
    with dbmod.get_db() as conn:
        orow = conn.execute("SELECT id, name, slug FROM orgs WHERE id = ?", (user.get("org_id"),)).fetchone()
    org = {"id": user.get("org_id"), "name": orow["name"] if orow else "", "slug": orow["slug"] if orow else ""}
    return {"access_token": token, "token_type": "bearer", "user": _user_out(user), "org": org}


@router.get("/me")
def me(user: dict = Depends(get_current_user)):
    """Return the current user plus their organization ids."""
    from genesis_api.security import get_user_org_ids, sanitize_user

    clean = sanitize_user(user)
    clean["is_active"] = bool(int(user.get("is_active", 1)))
    flat = UserOut(**_user_out(user)).model_dump()
    return {"user": flat, "org_ids": get_user_org_ids(str(user["id"])), "profile": clean,
            "id": flat["id"], "email": flat["email"], "data": flat}


@router.post("/apikeys", status_code=status.HTTP_201_CREATED)
def create_api_key(user: dict = Depends(get_current_user)):
    """Issue a new API key. The plain value is shown exactly once."""
    from genesis_api.security import generate_api_key

    plain, digest = generate_api_key()
    now = dbmod.now_iso()
    with dbmod.get_db() as conn:
        conn.execute(
            "UPDATE users SET api_key_hash = ?, updated_at = ? WHERE id = ?",
            (digest, now, str(user["id"])),
        )
        conn.execute(
            "INSERT INTO audit_logs(id, org_id, actor_id, action, entity, entity_id,"
            " meta_json, request_id, created_at) VALUES (?, ?, ?, ?, ?, ?, '{}', '', ?)",
            (
                dbmod.gen_id(),
                str(user.get("org_id") or ""),
                str(user["id"]),
                "auth.apikey.create",
                "user",
                str(user["id"]),
                now,
            ),
        )
    return {"api_key": plain, "prefix": plain[:7] + "...", "created_at": now}


@router.get("/apikeys")
def list_api_keys(user: dict = Depends(get_current_user)):
    """Report whether the current user has an active API key (never the value)."""
    with dbmod.get_db() as conn:
        row = conn.execute(
            "SELECT api_key_hash, updated_at FROM users WHERE id = ?", (str(user["id"]),)
        ).fetchone()
    has_key = bool(row and row["api_key_hash"])
    return {"active": has_key, "updated_at": row["updated_at"] if row else None}


@router.delete("/apikeys", status_code=status.HTTP_204_NO_CONTENT)
def revoke_api_key(user: dict = Depends(get_current_user)):
    """Revoke the current user's API key."""
    with dbmod.get_db() as conn:
        conn.execute(
            "UPDATE users SET api_key_hash = NULL, updated_at = ? WHERE id = ?",
            (dbmod.now_iso(), str(user["id"])),
        )
    return None


# ---------------------------------------------------------------------------
# OAuth login (GitHub + Google, stdlib urllib only — no new dependencies).
# ---------------------------------------------------------------------------

_SUPPORTED_OAUTH_PROVIDERS = ("github", "google")
_OAUTH_STATE_TTL_S = 600  # states are valid for 10 minutes
_OAUTH_HTTP_TIMEOUT_S = 15

_GITHUB_AUTHORIZE_URL = "https://github.com/login/oauth/authorize"
_GITHUB_TOKEN_URL = "https://github.com/login/oauth/access_token"
_GITHUB_USER_URL = "https://api.github.com/user"
_GITHUB_EMAILS_URL = "https://api.github.com/user/emails"
_GOOGLE_AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
_GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
_GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"

_OAUTH_ACCOUNTS_DDL = """CREATE TABLE IF NOT EXISTS oauth_accounts (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL,
  user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  provider TEXT NOT NULL,
  provider_sub TEXT NOT NULL,
  email TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  UNIQUE(provider, provider_sub)
)"""


class OAuthCallbackIn(BaseModel):
    """Body for ``POST /oauth/{provider}/callback``."""

    model_config = ConfigDict(extra="ignore")

    code: str = ""
    state: str = ""


def sign_oauth_state(provider: str = "") -> str:
    """Create a ``<unix_ts>.<hmac_hex>`` state token signed with SECRET_KEY."""
    ts = str(int(time.time()))
    base = f"{provider}:{ts}" if provider else ts
    sig = hmac.new(
        str(get_settings().secret_key or "").encode("utf-8"),
        base.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"{ts}.{sig}"


def verify_oauth_state(state: str, provider: str = "") -> bool:
    """Return True when ``state`` has a valid signature and is < 10 min old."""
    try:
        ts_s, sig = str(state or "").split(".", 1)
        ts = int(ts_s)
    except (ValueError, AttributeError):
        return False
    now = int(time.time())
    if ts <= 0 or ts > now + 60 or now - ts > _OAUTH_STATE_TTL_S:
        return False
    secret = str(get_settings().secret_key or "").encode("utf-8")
    candidates = [ts_s]
    if provider:
        candidates.append(f"{provider}:{ts_s}")
    for base in candidates:
        expected = hmac.new(secret, base.encode("utf-8"), hashlib.sha256).hexdigest()
        if hmac.compare_digest(sig, expected):
            return True
    return False


def _oauth_client(provider: str) -> tuple[str, str]:
    settings = get_settings()
    if provider == "github":
        return settings.oauth_github_client_id, settings.oauth_github_client_secret
    if provider == "google":
        return settings.oauth_google_client_id, settings.oauth_google_client_secret
    return "", ""


def _oauth_redirect_uri(provider: str) -> str:
    base = str(get_settings().oauth_redirect_base or "").rstrip("/")
    return f"{base}/{provider}/callback"


def _oauth_provider_error(message: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail={"code": "oauth_provider_error", "message": message},
    )


def _oauth_http_json(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    form: dict[str, str] | None = None,
) -> dict | list:
    """Perform one provider HTTP call and return the decoded JSON body."""
    data: bytes | None = None
    hdrs = dict(headers or {})
    if form is not None:
        data = urllib.parse.urlencode({k: str(v) for k, v in form.items()}).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/x-www-form-urlencoded")
    hdrs.setdefault("Accept", "application/json")
    hdrs.setdefault("User-Agent", "genesis-api-oauth/1.0")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        resp = urllib.request.urlopen(req, timeout=_OAUTH_HTTP_TIMEOUT_S)
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        raise _oauth_provider_error("OAuth provider request failed") from exc
    try:
        raw = resp.read()
    except (OSError, TimeoutError, ValueError) as exc:
        raise _oauth_provider_error("OAuth provider request failed") from exc
    finally:
        try:
            resp.close()
        except Exception:
            pass
    try:
        text = raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
        parsed = json.loads(text)
    except (ValueError, UnicodeDecodeError) as exc:
        raise _oauth_provider_error("OAuth provider returned invalid data") from exc
    if not isinstance(parsed, (dict, list)):
        raise _oauth_provider_error("OAuth provider returned invalid data")
    return parsed


def _oauth_exchange_code(
    provider: str, code: str, redirect_uri: str, client_id: str, client_secret: str
) -> str:
    if provider == "github":
        token_url = _GITHUB_TOKEN_URL
        form = {
            "client_id": client_id,
            "client_secret": client_secret,
            "code": code,
            "redirect_uri": redirect_uri,
        }
    else:
        token_url = _GOOGLE_TOKEN_URL
        form = {
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        }
    data = _oauth_http_json("POST", token_url, form=form)
    if not isinstance(data, dict):
        raise _oauth_provider_error("OAuth token exchange failed")
    access_token = str(data.get("access_token") or "")
    if not access_token:
        raise _oauth_provider_error("OAuth token exchange failed")
    return access_token


def _oauth_fetch_profile(provider: str, access_token: str) -> dict[str, str]:
    """Return ``{provider_sub, email, display_name}``; 400 when no verified email."""
    authz = {"Authorization": f"Bearer {access_token}"}
    if provider == "github":
        me = _oauth_http_json("GET", _GITHUB_USER_URL, headers=authz)
        if not isinstance(me, dict):
            raise _oauth_provider_error("OAuth user lookup failed")
        provider_sub = str(me.get("id") or "")
        email = str(me.get("email") or "").strip().lower()
        display_name = str(me.get("name") or me.get("login") or "")
        verified = bool(email)
        if not email:
            emails = _oauth_http_json("GET", _GITHUB_EMAILS_URL, headers=authz)
            if isinstance(emails, list):
                for want_primary in (True, False):
                    for entry in emails:
                        if not isinstance(entry, dict):
                            continue
                        if entry.get("email") and entry.get("verified") and (
                            not want_primary or entry.get("primary")
                        ):
                            email = str(entry["email"]).strip().lower()
                            break
                    if email:
                        break
            verified = bool(email)
    else:
        info = _oauth_http_json("GET", _GOOGLE_USERINFO_URL, headers=authz)
        if not isinstance(info, dict):
            raise _oauth_provider_error("OAuth user lookup failed")
        provider_sub = str(info.get("sub") or "")
        email = str(info.get("email") or "").strip().lower()
        display_name = str(info.get("name") or "")
        verified = bool(email) and str(info.get("email_verified")).lower() in (
            "1", "true", "yes", "on",
        )
    if not provider_sub or not email or not verified:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "no_verified_email",
                    "message": "OAuth provider did not return a verified email"},
        )
    return {"provider_sub": provider_sub, "email": email, "display_name": display_name}


def _oauth_upsert_user_and_link(
    *,
    provider: str,
    provider_sub: str,
    email: str,
    display_name: str,
    request_id: str,
) -> tuple[dict, dict]:
    """Find-or-create the user (personal org like register) and link oauth_accounts."""
    email = email.strip().lower()
    display_name = display_name.strip() or email.split("@")[0]
    now = dbmod.now_iso()
    with dbmod.get_db() as conn:
        conn.execute(_OAUTH_ACCOUNTS_DDL)
        row = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if row is None:
            org_id = dbmod.gen_id()
            org_name = f"{email.split('@')[0]}'s org"
            slug = _unique_slug(conn, org_name)
            conn.execute(
                "INSERT INTO orgs(id, name, slug, plan, created_at, updated_at)"
                " VALUES (?, ?, ?, 'free', ?, ?)",
                (org_id, org_name, slug, now, now),
            )
            conn.execute(
                "INSERT OR IGNORE INTO budgets(id, org_id, project_id, period,"
                " limit_usd, spent_usd, created_at, updated_at)"
                " VALUES (?, ?, '', ?, ?, 0, ?, ?)",
                (
                    dbmod.gen_id(),
                    org_id,
                    get_settings().budget_default_period,
                    get_settings().budget_default_limit_usd,
                    now,
                    now,
                ),
            )
            user_id = dbmod.gen_id()
            conn.execute(
                "INSERT INTO users(id, org_id, email, password_hash, display_name,"
                " role, is_active, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, 'member', 1, ?, ?)",
                (
                    user_id,
                    org_id,
                    email,
                    "oauth$" + secrets.token_hex(32),
                    display_name,
                    now,
                    now,
                ),
            )
            conn.execute(
                "INSERT OR IGNORE INTO org_members(id, org_id, user_id, role, created_at)"
                " VALUES (?, ?, ?, 'owner', ?)",
                (dbmod.gen_id(), org_id, user_id, now),
            )
            conn.execute(
                "INSERT INTO audit_logs(id, org_id, actor_id, action, entity, entity_id,"
                " meta_json, request_id, created_at) VALUES (?, ?, ?, ?, ?, ?, '{}', ?, ?)",
                (
                    dbmod.gen_id(),
                    org_id,
                    user_id,
                    "auth.oauth.register",
                    "user",
                    user_id,
                    request_id,
                    now,
                ),
            )
            user = dbmod.row_to_dict(
                conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            )
            org = {"id": org_id, "name": org_name, "slug": slug}
        else:
            user = dbmod.row_to_dict(row)
            if int(user.get("is_active", 1)) != 1:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={"code": "inactive", "message": "Account is disabled"},
                )
            orow = conn.execute(
                "SELECT id, name, slug FROM orgs WHERE id = ?", (user.get("org_id"),)
            ).fetchone()
            org = {
                "id": user.get("org_id"),
                "name": orow["name"] if orow else "",
                "slug": orow["slug"] if orow else "",
            }
        conn.execute(
            "INSERT OR IGNORE INTO oauth_accounts(id, org_id, user_id, provider,"
            " provider_sub, email, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (dbmod.gen_id(), org["id"], user["id"], provider, provider_sub, email, now),
        )
        conn.execute(
            "UPDATE oauth_accounts SET user_id = ?, org_id = ?, email = ?"
            " WHERE provider = ? AND provider_sub = ?",
            (user["id"], org["id"], email, provider, provider_sub),
        )
        conn.execute(
            "INSERT INTO audit_logs(id, org_id, actor_id, action, entity, entity_id,"
            " meta_json, request_id, created_at) VALUES (?, ?, ?, ?, ?, ?, '{}', ?, ?)",
            (
                dbmod.gen_id(),
                org["id"],
                user["id"],
                "auth.oauth.login",
                "user",
                user["id"],
                request_id,
                now,
            ),
        )
    return user, org


def _require_oauth_provider(provider: str) -> str:
    normalized = provider.strip().lower()
    if normalized not in _SUPPORTED_OAUTH_PROVIDERS:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found",
                    "message": f"Unknown OAuth provider '{provider}'"},
        )
    return normalized


@router.get("/oauth/{provider}/start")
def oauth_start(provider: str):
    """Return the provider authorization URL plus a signed ``state`` token."""
    provider = _require_oauth_provider(provider)
    client_id, client_secret = _oauth_client(provider)
    if not client_id or not client_secret:
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail={"code": "not_configured",
                    "message": f"OAuth provider '{provider}' is not configured"},
        )
    redirect_uri = _oauth_redirect_uri(provider)
    state = sign_oauth_state(provider)
    if provider == "github":
        params = {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": "read:user user:email",
            "state": state,
        }
        authorization_url = _GITHUB_AUTHORIZE_URL + "?" + urllib.parse.urlencode(params)
    else:
        params = {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": "openid email profile",
            "access_type": "online",
            "state": state,
        }
        authorization_url = _GOOGLE_AUTHORIZE_URL + "?" + urllib.parse.urlencode(params)
    return {"authorization_url": authorization_url, "state": state}


@router.post("/oauth/{provider}/callback", response_model=TokenOut)
def oauth_callback(provider: str, body: OAuthCallbackIn, request: Request):
    """Exchange ``code`` for a provider token, upsert the user, return a JWT."""
    from genesis_api.security import create_access_token

    provider = _require_oauth_provider(provider)
    if not verify_oauth_state(body.state or "", provider):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "bad_state",
                    "message": "Invalid or expired OAuth state"},
        )
    code = (body.code or "").strip()
    if not code:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "invalid_code",
                    "message": "Missing OAuth authorization code"},
        )
    client_id, client_secret = _oauth_client(provider)
    if not client_id or not client_secret:
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail={"code": "not_configured",
                    "message": f"OAuth provider '{provider}' is not configured"},
        )
    redirect_uri = _oauth_redirect_uri(provider)
    provider_token = _oauth_exchange_code(
        provider, code, redirect_uri, client_id, client_secret
    )
    profile = _oauth_fetch_profile(provider, provider_token)
    user, org = _oauth_upsert_user_and_link(
        provider=provider,
        provider_sub=profile["provider_sub"],
        email=profile["email"],
        display_name=profile["display_name"],
        request_id=request.headers.get("x-request-id", ""),
    )
    token = create_access_token(
        str(user["id"]), {"org_id": org["id"], "role": user.get("role")}
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": _user_out(user),
        "org": org,
    }
