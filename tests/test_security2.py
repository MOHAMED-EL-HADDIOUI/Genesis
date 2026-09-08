"""SECURITY-V2 tests: vuln lifecycle, SBOM, redaction, secrets, sanitizer, schemas."""
import json
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from packages.llm import sanitize as sanitizer_mod  # noqa: E402
from packages.llm import schemas as plan_schemas  # noqa: E402
from packages.security import redact, sbom, vuln  # noqa: E402
from packages.security.scanner import scan_text  # noqa: E402

from .conftest import auth_headers, register_and_login  # noqa: E402


@pytest.fixture(autouse=True)
def _reset_rate_limiter():
    """Test-only isolation: the auth register/login limiter is process-global.

    This workstream adds registrations to the suite; without a reset the
    shared 30/min sliding window would starve later test modules (429s).
    Clearing restores the pre-existing budget profile. Production code
    is untouched.
    """
    try:
        from genesis_api.routers import auth as _auth_router

        _auth_router._hits.clear()
    except Exception:
        pass
    yield

FAKE_SK = "sk-test-abcDEF1234567890XYZ"
FAKE_AKIA = "AKIAIOSFODNN7EXAMPLE"  # fixture: not a real secret (AWS docs example key)
FAKE_KEY_BLOCK = "-----BEGIN PRIVATE KEY-----\nMIIEvgIBADANBg==\n-----END PRIVATE KEY-----"


def _memdb():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    return conn


# ---------------------------------------------------------------------------
# vuln lifecycle + policy
# ---------------------------------------------------------------------------

def test_vuln_unify_and_lifecycle():
    scan_hits = scan_text(f'api_key = "{FAKE_SK}"\n')
    assert scan_hits, "scanner must flag the fake key"
    findings = vuln.unify(
        scanner_findings=scan_hits,
        dep_audit=[{"name": "django", "version": "1.11",
                    "severity": "critical", "cve": "CVE-2019-19844"}],
        secret_hits=[{"file": "app.py", "line": 3, "evidence": FAKE_AKIA}],
    )
    assert len(findings) >= 3
    assert any(f.severity == "critical" and f.cve == "CVE-2019-19844" for f in findings)

    conn = _memdb()
    ids = [vuln.save_finding(conn, "org1", "proj1", f) for f in findings]
    assert len(set(ids)) == len(ids)
    row = conn.execute("SELECT confidence, evidence, cve, remediation FROM issues"
                       " WHERE id = ?", (ids[0],)).fetchone()
    assert row is not None and row["cve"] is not None

    for wanted in ("accepted", "fixed"):
        out = vuln.transition(conn, ids[0], wanted)
        assert out["status"] == wanted
    resolved = conn.execute("SELECT resolved_at FROM issues WHERE id = ?",
                            (ids[0],)).fetchone()
    assert resolved["resolved_at"], "terminal status must stamp resolved_at"
    with pytest.raises(ValueError):
        vuln.transition(conn, ids[0], "bogus")
    conn.close()


def test_policy_blocks_critical():
    findings = [vuln.Finding(severity="critical", source="sast"),
                vuln.Finding(severity="low", source="sast")]
    verdict = vuln.policy_check(findings, {"block_on_critical": True,
                                           "block_on_high": False})
    assert verdict["pass"] is False
    assert len(verdict["violations"]) == 1
    ok_verdict = vuln.policy_check(findings[1:], {"block_on_critical": True,
                                                  "block_on_high": True})
    assert ok_verdict == {"pass": True, "violations": []}


# ---------------------------------------------------------------------------
# sbom
# ---------------------------------------------------------------------------

def test_sbom_detects_imports_and_sources():
    doc = sbom.build_sbom([
        {"path": "app.py",
         "content": "import os\nimport requests\nfrom mymod import thing\n"},
        {"path": "mymod.py", "content": "import json\n"},
    ])
    assert doc["format"] == "genesis-sbom-1"
    by_name = {c["name"]: c for c in doc["components"]}
    assert by_name["os"]["source"] == "stdlib"
    assert by_name["requests"]["source"] == "third-party"
    assert by_name["mymod"]["source"] == "local"
    assert by_name["requests"]["version"] == "unknown"
    assert by_name["requests"]["license"] == "unknown"
    assert "app.py" in by_name["requests"]["usage"]
    json.dumps(doc)  # must be valid JSON


# ---------------------------------------------------------------------------
# redaction
# ---------------------------------------------------------------------------

def test_redact_finds_fixtures_and_guard_raises():
    for secret in (FAKE_SK, FAKE_AKIA, FAKE_KEY_BLOCK,
                   "Authorization: Bearer abcDEF1234567890xyz"):
        clean, count = redact.redact(f"leak: {secret}")
        assert count >= 1, secret
        assert secret not in clean
    clean, count = redact.redact("nothing sensitive here")
    assert (clean, count) == ("nothing sensitive here", 0)
    with pytest.raises(ValueError):
        redact.assert_no_secrets({"body": f"token={FAKE_SK}", "title": "ok"})
    redact.assert_no_secrets({"title": "plain title", "body": "plain body"})
    assert FAKE_SK not in redact.sanitize_error(f"boom {FAKE_SK}")
    assert FAKE_SK not in json.dumps(
        redact.sanitize_event({"meta": {"token": FAKE_SK}}))


# ---------------------------------------------------------------------------
# secrets endpoint: value stored, never leaked
# ---------------------------------------------------------------------------

def test_secret_value_never_leaks(client, tmp_db_path):
    from genesis_api import db as dbmod

    token, _, _ = register_and_login(client)
    secret_value = "sk-test-NEVERLEAK1234567890abcdef"
    r = client.post("/api/v1/org/secrets",
                    json={"name": "payments-key", "value": secret_value},
                    headers=auth_headers(token))
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["name"] == "payments-key" and body["ref_id"]
    assert secret_value not in json.dumps(body)

    # listing refs must not include the value
    r = client.get("/api/v1/org/secrets", headers=auth_headers(token))
    assert r.status_code == 200, r.text
    assert secret_value not in r.text

    # redaction-check is a safe count
    r = client.get("/api/v1/org/redaction-check", headers=auth_headers(token))
    assert r.status_code == 200, r.text
    assert r.json()["pattern_count"] == len(redact.SECRET_PATTERNS)

    # server-side resolve still works (proves the value WAS stored)
    with dbmod.get_db() as conn:
        row = conn.execute("SELECT org_id FROM secrets_refs WHERE name = ?",
                           ("payments-key",)).fetchone()
        from genesis_api.routers import safety as safety_router

        assert safety_router.resolve_secret(conn, row["org_id"],
                                            "payments-key") == secret_value
        # ... while audit/issues/events stores hold no trace of it
        for table, col in (("audit_logs", "meta_json"), ("issues", "body"),
                           ("incident_events", "message")):
            try:
                cols = {c[1] for c in
                        conn.execute(f"PRAGMA table_info({table})").fetchall()}
            except Exception:
                continue
            if table == "issues":
                check_cols = [c for c in ("body", "evidence", "title") if c in cols]
            elif table == "audit_logs":
                check_cols = [c for c in ("meta_json",) if c in cols]
            else:
                check_cols = [col] if col in cols else []
            for check in check_cols:
                hits = conn.execute(
                    f"SELECT COUNT(*) AS n FROM {table} WHERE {check} LIKE ?",
                    (f"%{secret_value}%",)).fetchone()
                assert int(hits["n"]) == 0, (table, check)


# ---------------------------------------------------------------------------
# sanitizer
# ---------------------------------------------------------------------------

def test_sanitizer_drops_secret_file_and_logs():
    san = sanitizer_mod.ContextSanitizer()
    assert san.classify_data(f"key={FAKE_SK}") == "secret"
    assert san.classify_data("hello world") == "public"
    clean, log = san.sanitize_for_llm(
        f"prompt with {FAKE_SK} inside",
        files=[{"path": "leak.py", "content": f"token = '{FAKE_SK}'"},
               {"path": "ok.py", "content": "def add(a, b): return a + b"}],
    )
    assert "leak.py" in log["dropped_files"]
    assert "ok.py" not in log["dropped_files"]
    assert log["redactions"] >= 1 and log["kept_tokens"] > 0
    assert FAKE_SK not in clean


# ---------------------------------------------------------------------------
# plan schemas
# ---------------------------------------------------------------------------

def test_schemas_validate_reject_and_retry():
    ok, errors = plan_schemas.ArchitecturePlan(
        summary="svc", components=["api"]).validate()
    assert ok and errors == []
    bad = plan_schemas.PatchPlan(summary="x", files=[])
    ok, errors = bad.validate()
    assert not ok and errors
    dep = plan_schemas.DeploymentPlan(environment="", steps=[], rollback="")
    assert dep.validate()[0] is False

    calls = {"n": 0}

    def flaky_llm(attempt, errs):
        calls["n"] += 1
        assert errs, "retry must receive the validation errors"
        return {"summary": "fixed", "cases": [{"name": "t1"}]}

    obj, attempts = plan_schemas.validate_or_retry(
        {"summary": "", "cases": []}, plan_schemas.TestPlan, flaky_llm)
    assert obj is not None and obj.summary == "fixed"
    assert attempts == 2 and calls["n"] == 1
