"""SECRET BROKER tests (v0.4 workstream C2).

Broker-level (sqlite :memory:) + additive router checks. Cloud providers
without credentials SKIP (not fail). Audit rows must contain zero secret
values; injected values must be scrubbable from fake log/event/artifact
strings via ``redact_all``.
"""
import json
import os
import sqlite3
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for candidate in (ROOT, ROOT / "apps" / "api"):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))
if str(ROOT / "packages") not in sys.path:
    sys.path.insert(0, str(ROOT / "packages"))

from packages.secrets.broker import SecretBroker  # noqa: E402
from packages.secrets.providers import (  # noqa: E402
    AwsSecretsProvider,
    AzureVaultProvider,
    EnvSecretProvider,
    GcpSecretProvider,
    HttpVaultProvider,
    SecretDenyError,
    UnavailableError,
)


@pytest.fixture()
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    yield c
    c.close()


@pytest.fixture()
def broker(conn):
    return SecretBroker(conn, "org-test", actor="tester")


# ---------------------------------------------------------------------------
# Stub Vault (KV-v2 minimal) for HttpVaultProvider roundtrips
# ---------------------------------------------------------------------------

class _VaultStub(BaseHTTPRequestHandler):
    store: dict[str, str] = {}

    def _send(self, code, body):
        raw = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _name(self):
        # /v1/<mount>/data/<name>
        parts = self.path.split("/v1/", 1)[-1].split("/data/", 1)
        return parts[1] if len(parts) == 2 else ""

    def do_GET(self):
        if "/data/" not in self.path:
            return self._send(404, {})
        name = self._name()
        if name not in self.store:
            return self._send(404, {"errors": ["not found"]})
        return self._send(200, {"data": {"data": {"value": self.store[name]}}})

    def do_PUT(self):
        return self._handle_write()

    def do_POST(self):
        return self._handle_write()

    def _handle_write(self):
        if "/data/" not in self.path:
            return self._send(404, {})
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length).decode() or "{}")
        self.store[self._name()] = str(body.get("data", {}).get("value", ""))
        return self._send(200, {"data": {}})

    def log_message(self, *a):  # quiet
        pass


@pytest.fixture()
def vault_server():
    _VaultStub.store = {}
    srv = HTTPServer(("127.0.0.1", 0), _VaultStub)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


# ---------------------------------------------------------------------------
# env grant + inject + expiry
# ---------------------------------------------------------------------------

def test_env_grant_inject_roundtrip(conn, broker, monkeypatch):
    monkeypatch.setenv("BROKER_TEST_API_KEY", "env-super-secret-001")
    grant = broker.grant("BROKER_TEST_API_KEY", provider="env",
                         scopes={"agents": ["coder"]}, ttl_s=600)
    assert grant["name"] == "BROKER_TEST_API_KEY"
    assert grant["expires_at"]

    env = broker.inject(["BROKER_TEST_API_KEY"],
                        {"agent": "coder", "task": "t1", "policy_ok": True})
    assert env == {"BROKER_TEST_API_KEY": "env-super-secret-001"}

    meta = broker.meta("BROKER_TEST_API_KEY")
    assert meta["provider"] == "env"
    assert meta["scopes"] == {"agents": ["coder"]}
    assert "env-super-secret-001" not in json.dumps(meta)


def test_expired_grant_uninjectable_and_swept(conn, broker, monkeypatch):
    monkeypatch.setenv("BROKER_TEST_TTL", "short-lived-value")
    broker.grant("BROKER_TEST_TTL", provider="env", ttl_s=-5)  # already expired
    with pytest.raises(KeyError):
        broker.inject(["BROKER_TEST_TTL"],
                      {"agent": "coder", "task": "t1", "policy_ok": True})
    swept = broker.expire_sweep()
    assert "BROKER_TEST_TTL" in swept
    assert broker.list_grants() == []


# ---------------------------------------------------------------------------
# stub-Vault put/get/rotate roundtrip
# ---------------------------------------------------------------------------

def test_stub_vault_roundtrip_and_rotate(conn, vault_server):
    prov = HttpVaultProvider(addr=vault_server, token="stub-token")
    ref = prov.put("svc/db", "vault-initial-value")
    assert "svc/db" in ref
    assert prov.get("svc/db") == "vault-initial-value"
    caps = prov.capabilities()
    assert caps == {"rotation": True, "versioning": True,
                    "expiry": False, "audit": True}

    broker = SecretBroker(conn, "org-vault",
                          providers={"vault": prov}, actor="tester")
    # Seed vault directly, then grant (grant resolves via provider.get).
    prov.put("DB_PASSWORD", "vault-db-pass-1")
    broker.grant("DB_PASSWORD", provider="vault", ttl_s=600)
    env = broker.inject(["DB_PASSWORD"],
                        {"agent": "runner", "task": "t9", "policy_ok": True})
    assert env == {"DB_PASSWORD": "vault-db-pass-1"}

    before = env["DB_PASSWORD"]
    result = broker.rotate("DB_PASSWORD")
    after = broker.inject(["DB_PASSWORD"],
                          {"agent": "runner", "task": "t10", "policy_ok": True})["DB_PASSWORD"]
    assert result["value_changed"] is True
    assert after != before
    assert after == prov.get("DB_PASSWORD")


# ---------------------------------------------------------------------------
# cloud providers without creds -> SKIPPED
# ---------------------------------------------------------------------------

def _skip_without_creds(provider_cls, needed):
    try:
        prov = provider_cls()
        try:
            prov.get("anything")
        except UnavailableError as exc:
            pytest.skip(f"{provider_cls.__name__} unavailable: {exc}")
        # A live backend answered — assert shape only, never values.
        assert prov.capabilities()["audit"] is True
    except UnavailableError as exc:
        pytest.skip(f"{provider_cls.__name__} unavailable: {exc}")


def test_aws_without_creds_skipped(monkeypatch):
    for var in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_PROFILE",
                "AWS_ROLE_ARN", "AWS_WEB_IDENTITY_TOKEN_FILE",
                "AWS_CONTAINER_CREDENTIALS_FULL_URI"):
        monkeypatch.delenv(var, raising=False)
    _skip_without_creds(AwsSecretsProvider, "aws")


def test_gcp_without_creds_skipped(monkeypatch):
    for var in ("GOOGLE_APPLICATION_CREDENTIALS", "GCP_SERVICE_ACCOUNT_KEY",
                "GOOGLE_ACCESS_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    _skip_without_creds(GcpSecretProvider, "gcp")


def test_azure_without_creds_skipped(monkeypatch):
    for var in ("AZURE_CLIENT_ID", "AZURE_CLIENT_SECRET", "AZURE_TENANT_ID",
                "IDENTITY_ENDPOINT", "AZURE_ACCESS_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    _skip_without_creds(AzureVaultProvider, "azure")


def test_cloud_capability_matrix_declared():
    assert EnvSecretProvider().capabilities() == {
        "rotation": False, "versioning": False, "expiry": False, "audit": False}
    for cls in (AwsSecretsProvider, GcpSecretProvider, AzureVaultProvider):
        caps = cls().capabilities()
        assert set(caps) == {"rotation", "versioning", "expiry", "audit"}


# ---------------------------------------------------------------------------
# denied injection without policy_ok
# ---------------------------------------------------------------------------

def test_denied_injection_without_policy(conn, broker, monkeypatch):
    monkeypatch.setenv("BROKER_TEST_DENY", "deny-me-value")
    broker.grant("BROKER_TEST_DENY", provider="env")
    with pytest.raises(SecretDenyError):
        broker.inject(["BROKER_TEST_DENY"], {"agent": "coder", "task": "t1"})
    with pytest.raises(SecretDenyError):
        broker.inject(["BROKER_TEST_DENY"],
                      {"agent": "coder", "task": "t1", "policy_ok": False})
    with pytest.raises(SecretDenyError):
        broker.inject_for_runtime(["BROKER_TEST_DENY"], policy_ok=False,
                                  context={"agent": "runtime"})


def test_inject_for_runtime_mapping(conn, broker, monkeypatch):
    monkeypatch.setenv("db-pass", "runtime-secret-42")
    broker.grant("db-pass", provider="env")
    env = broker.inject_for_runtime([{"name": "db-pass", "env": "DB_PASSWORD"}],
                                    policy_ok=True,
                                    context={"agent": "runtime", "task": "r1"})
    assert env == {"DB_PASSWORD": "runtime-secret-42"}


# ---------------------------------------------------------------------------
# audit rows contain zero secret values
# ---------------------------------------------------------------------------

def test_audit_rows_hold_no_values(conn, broker, monkeypatch):
    monkeypatch.setenv("BROKER_TEST_AUDIT", "audit-sensitive-value-xyz")
    broker.grant("BROKER_TEST_AUDIT", provider="env", ttl_s=600)
    broker.inject(["BROKER_TEST_AUDIT"],
                  {"agent": "coder", "task": "t1", "policy_ok": True})
    try:
        broker.inject(["BROKER_TEST_AUDIT"], {"agent": "coder", "policy_ok": False})
    except SecretDenyError:
        pass
    try:
        broker.rotate("BROKER_TEST_AUDIT")
    except UnavailableError:
        pass  # env has no rotation; denial path still audited
    broker.revoke("BROKER_TEST_AUDIT")

    rows = conn.execute("SELECT action, meta_json FROM audit_logs").fetchall()
    assert rows, "expected audit rows"
    for row in rows:
        blob = f"{row[0]} {row[1]}"
        assert "audit-sensitive-value-xyz" not in blob, f"leak in {row[0]}: {row[1]}"


# ---------------------------------------------------------------------------
# leak-negative: redact catches injected value in fake log/event/artifact
# ---------------------------------------------------------------------------

def test_redact_catches_injected_value(conn, broker, monkeypatch):
    monkeypatch.setenv("BROKER_TEST_LEAK", "leak-token-abc-123-ZZZ")
    broker.grant("BROKER_TEST_LEAK", provider="env")
    env = broker.inject(["BROKER_TEST_LEAK"],
                        {"agent": "coder", "task": "t1", "policy_ok": True})
    value = env["BROKER_TEST_LEAK"]

    fake_log = f"INFO starting job with password={value} done"
    fake_event = json.dumps({"event": "run.finished",
                             "data": {"stdout": f"token {value} echoed"}})
    fake_artifact = f"# report\nconnection string: postgres://u:{value}@db:5432/app"

    for text in (fake_log, fake_event, fake_artifact):
        clean, n = broker.redact_all(text)
        assert value not in clean, f"value leaked: {clean}"
        assert n >= 1
