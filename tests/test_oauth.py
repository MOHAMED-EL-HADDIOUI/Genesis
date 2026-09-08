"""OAuth login tests (GitHub + Google). Fully offline: urllib stubbed."""
import json
import urllib.request

import pytest

from .conftest import require_app

GITHUB_USER = {"id": 1234567, "login": "octo-user", "email": None, "name": "Octo User"}
GITHUB_EMAILS = [
    {"email": "oauth_user@example.com", "primary": True, "verified": True},
    {"email": "other@example.com", "primary": False, "verified": False},
]
GOOGLE_INFO = {
    "sub": "google-sub-123",
    "email": "google_user@example.com",
    "email_verified": True,
    "name": "Google User",
}


class _FakeResp:
    def __init__(self, payload):
        self._payload = payload

    def read(self):
        return json.dumps(self._payload).encode("utf-8")

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _install_stub(monkeypatch, calls):
    def fake_urlopen(req, *args, **kwargs):
        url = req.full_url if isinstance(req, urllib.request.Request) else str(req)
        calls.append(url)
        if "user/emails" in url:
            return _FakeResp(GITHUB_EMAILS)
        if "api.github.com/user" in url:
            return _FakeResp(GITHUB_USER)
        if "github.com/login/oauth/access_token" in url:
            return _FakeResp({"access_token": "stub-github-token", "token_type": "bearer"})
        if "oauth2.googleapis.com/token" in url:
            return _FakeResp({"access_token": "stub-google-token", "token_type": "Bearer"})
        if "userinfo" in url:
            return _FakeResp(GOOGLE_INFO)
        raise AssertionError(f"unexpected oauth URL in offline stub: {url}")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)


@pytest.fixture(autouse=True)
def _restore_settings():
    yield
    from genesis_api.config import reload_settings

    try:
        reload_settings()
    except Exception:
        pass


def _configure(monkeypatch, provider):
    from genesis_api.config import reload_settings

    if provider == "github":
        monkeypatch.setenv("OAUTH_GITHUB_CLIENT_ID", "test-github-client-id")
        monkeypatch.setenv("OAUTH_GITHUB_CLIENT_SECRET", "test-github-client-secret")
    else:
        monkeypatch.setenv("OAUTH_GOOGLE_CLIENT_ID", "test-google-client-id")
        monkeypatch.setenv("OAUTH_GOOGLE_CLIENT_SECRET", "test-google-client-secret")
    reload_settings()


def _unconfigure(monkeypatch):
    from genesis_api.config import reload_settings

    for name in (
        "OAUTH_GITHUB_CLIENT_ID",
        "OAUTH_GITHUB_CLIENT_SECRET",
        "OAUTH_GOOGLE_CLIENT_ID",
        "OAUTH_GOOGLE_CLIENT_SECRET",
    ):
        monkeypatch.delenv(name, raising=False)
    reload_settings()


def _count(table, where="", args=()):
    from genesis_api import db as dbmod

    with dbmod.get_db() as conn:
        row = conn.execute(f"SELECT COUNT(*) AS n FROM {table} {where}", args).fetchone()
        return int(row["n"])


def _code(body):
    return (body.get("error") or {}).get("code")


def test_start_unconfigured_returns_501(client, monkeypatch):
    require_app()
    _unconfigure(monkeypatch)
    for provider in ("github", "google"):
        r = client.get(f"/api/v1/auth/oauth/{provider}/start")
        assert r.status_code == 501, r.text
        assert _code(r.json()) == "not_configured"


def test_start_configured_url_contains_client_id(client, monkeypatch):
    require_app()
    _configure(monkeypatch, "github")
    r = client.get("/api/v1/auth/oauth/github/start")
    assert r.status_code == 200, r.text
    body = r.json()
    assert "test-github-client-id" in body["authorization_url"]
    assert body["state"]
    _configure(monkeypatch, "google")
    r = client.get("/api/v1/auth/oauth/google/start")
    assert r.status_code == 200, r.text
    assert "test-google-client-id" in r.json()["authorization_url"]


def test_github_callback_success_creates_user(client, monkeypatch):
    require_app()
    _configure(monkeypatch, "github")
    calls: list = []
    _install_stub(monkeypatch, calls)
    state = client.get("/api/v1/auth/oauth/github/start").json()["state"]
    r = client.post(
        "/api/v1/auth/oauth/github/callback", json={"code": "test-code", "state": state}
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["access_token"]
    assert body["user"]["email"] == "oauth_user@example.com"
    assert _count("users", "WHERE email = ?", ("oauth_user@example.com",)) == 1
    assert any("access_token" in u for u in calls)
    assert any("api.github.com/user" in u for u in calls)


def test_second_callback_links_same_user(client, monkeypatch):
    require_app()
    _configure(monkeypatch, "github")
    calls: list = []
    _install_stub(monkeypatch, calls)
    for _ in range(2):
        state = client.get("/api/v1/auth/oauth/github/start").json()["state"]
        r = client.post(
            "/api/v1/auth/oauth/github/callback",
            json={"code": "test-code", "state": state},
        )
        assert r.status_code == 200, r.text
    assert _count("users", "WHERE email = ?", ("oauth_user@example.com",)) == 1
    assert _count(
        "oauth_accounts", "WHERE provider = ? AND provider_sub = ?", ("github", "1234567")
    ) == 1


def test_google_callback_success(client, monkeypatch):
    require_app()
    _configure(monkeypatch, "google")
    calls: list = []
    _install_stub(monkeypatch, calls)
    state = client.get("/api/v1/auth/oauth/google/start").json()["state"]
    r = client.post(
        "/api/v1/auth/oauth/google/callback", json={"code": "test-code", "state": state}
    )
    assert r.status_code == 200, r.text
    assert r.json()["user"]["email"] == "google_user@example.com"


def test_tampered_state_returns_400(client, monkeypatch):
    require_app()
    _configure(monkeypatch, "github")
    calls: list = []
    _install_stub(monkeypatch, calls)
    state = client.get("/api/v1/auth/oauth/github/start").json()["state"]
    tampered = state[:-1] + ("0" if state[-1] != "0" else "1")
    r = client.post(
        "/api/v1/auth/oauth/github/callback",
        json={"code": "test-code", "state": tampered},
    )
    assert r.status_code == 400, r.text
    assert _code(r.json()) == "bad_state"
    assert calls == []


def test_unknown_provider_returns_404(client, monkeypatch):
    require_app()
    _configure(monkeypatch, "github")
    r = client.get("/api/v1/auth/oauth/bitbucket/start")
    assert r.status_code == 404, r.text
    r = client.post(
        "/api/v1/auth/oauth/bitbucket/callback",
        json={"code": "x", "state": "y"},
    )
    assert r.status_code == 404, r.text
