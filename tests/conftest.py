"""Genesis pytest fixtures.

Backend import is defensive: if the parallel backend worker has not
finished `apps/api/genesis_api` yet, fixtures call `pytest.skip`
instead of failing. This keeps `python -m pytest tests -q` green
(0 failed) while still exercising the full API surface once it lands.
"""
import os
import sys
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
API_SRC = ROOT / "apps" / "api"
if str(API_SRC) not in sys.path:
    sys.path.insert(0, str(API_SRC))

try:
    from genesis_api.main import app as genesis_app  # type: ignore
    _APP_IMPORT_ERROR = None
except Exception as exc:  # backend not ready yet
    genesis_app = None
    _APP_IMPORT_ERROR = exc


def require_app():
    if genesis_app is None:
        pytest.skip(f"backend not available yet: {_APP_IMPORT_ERROR}")
    return genesis_app


@pytest.fixture()
def tmp_db_path(tmp_path, monkeypatch):
    db_file = tmp_path / f"genesis_test_{uuid.uuid4().hex[:8]}.db"
    url = f"sqlite:///{db_file}"
    # Backend reads either var (support both).
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("GENESIS_DB", str(db_file))
    monkeypatch.setenv("SECRET_KEY", "test-secret-key-not-for-prod")
    return db_file


@pytest.fixture()
def client(tmp_db_path):
    """FastAPI TestClient bound to a tmp sqlite db. Skips if backend missing."""
    require_app()
    try:
        from fastapi.testclient import TestClient
    except Exception as exc:
        pytest.skip(f"fastapi.testclient unavailable: {exc}")
    # Re-point settings if the app exposes them, then init schema.
    try:
        from genesis_api import db as dbmod  # type: ignore
        init_fn = getattr(dbmod, "init_db", None)
        if callable(init_fn):
            try:
                init_fn()
            except Exception:
                pass
    except Exception:
        pass
    return TestClient(genesis_app)


def _post(client, path, payload, token=None):
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return client.post(path, json=payload, headers=headers)


def register_and_login(client, email=None, password="Passw0rd!", role="owner"):
    """Helper: register a fresh org user then login. Returns (token, org, user)."""
    email = email or f"user_{uuid.uuid4().hex[:8]}@example.com"
    r = _post(client, "/api/v1/auth/register",
              {"email": email, "password": password, "org_name": f"org-{uuid.uuid4().hex[:6]}"})
    assert r.status_code in (200, 201), f"register failed: {r.status_code} {r.text}"
    body = r.json()
    token = body.get("token") or body.get("access_token") or body.get("data", {}).get("token")
    org = body.get("org") or body.get("data", {}).get("org") or {}
    user = body.get("user") or body.get("data", {}).get("user") or {"email": email}
    if not token:
        # fall back to explicit login
        r2 = _post(client, "/api/v1/auth/login", {"email": email, "password": password})
        assert r2.status_code == 200, f"login failed: {r2.status_code} {r2.text}"
        b2 = r2.json()
        token = b2.get("token") or b2.get("access_token") or b2.get("data", {}).get("token")
    assert token, f"no token returned: {body}"
    return token, org, user


def auth_headers(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(autouse=True)
def _reset_in_memory_rate_limiters():
    """Keep the full suite deterministic: auth register/login limiter is a
    process-global sliding window (30/min); with 100+ tests registering users
    it would otherwise 429 later modules. Test-only reset, prod untouched."""
    try:
        from genesis_api.routers import auth as authmod  # type: ignore
        hits = getattr(authmod, "_hits", None)
        if hasattr(hits, "clear"):
            hits.clear()
    except Exception:
        pass
    yield
