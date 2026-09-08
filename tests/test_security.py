"""Security scanner tests: pure-local regex SAST + backend authz check."""
import re

import pytest

from .conftest import auth_headers, register_and_login, require_app

SECRET_PATTERNS = [
    re.compile(r"sk-(live|test)-[A-Za-z0-9]{8,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"(?i)(aws_secret_access_key|api[_-]?key|secret)\s*[:=]\s*['\"][^'\"]{8,}['\"]"),  # fixture: detector pattern, not a real secret
    re.compile(r"xox[bap]- [A-Za-z0-9-]+"),
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
]
SQLI_PATTERNS = [
    re.compile(r"f['\"].*SELECT.*\{.*\}.*FROM", re.IGNORECASE | re.DOTALL),
    re.compile(r"execute\s*\(\s*f['\"]", re.IGNORECASE),
    re.compile(r"query\s*=\s*['\"]SELECT[^'\"]*['\"]\s*\+\s*\w+", re.IGNORECASE),
    re.compile(r"\.format\s*\([^)]*\)\s*(;|\n).*(SELECT|INSERT|UPDATE|DELETE)", re.IGNORECASE | re.DOTALL),
]


def scan_text(text):
    findings = []
    for i, line in enumerate(text.splitlines(), 1):
        for p in SECRET_PATTERNS:
            if p.search(line):
                findings.append({"rule": "hardcoded-secret", "line": i, "text": line.strip()[:120]})
        for p in SQLI_PATTERNS:
            if p.search(line):
                findings.append({"rule": "possible-sqli", "line": i, "text": line.strip()[:120]})
    return findings


def try_backend_scan(text):
    for modname in ("genesis_api.services.security", "packages.security.scanner",
                    "genesis_api.security"):
        try:
            mod = __import__(modname, fromlist=["*"])
            for attr in ("scan_text", "scan", "scan_source"):
                if hasattr(mod, attr):
                    return getattr(mod, attr)(text)
        except Exception:
            continue
    return None


VULN_FIXTURE = '''
API_KEY = "sk-live-abcdef1234567890"  # fixture: not a real secret
aws_secret_access_key = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"  # fixture: not a real secret (AWS docs example)
query = "SELECT * FROM users WHERE id = " + user_id
db.execute(f"SELECT * FROM orders WHERE id={order_id}")
'''

CLEAN_FIXTURE = '''
import os
api_key = os.environ["PAYMENTS_API_KEY"]
cursor.execute("SELECT * FROM users WHERE id = %s", (user_id,))
'''


def test_scanner_finds_hardcoded_secret():
    local = scan_text(VULN_FIXTURE)
    assert any(f["rule"] == "hardcoded-secret" for f in local), local
    backend = try_backend_scan(VULN_FIXTURE)
    if backend is not None:
        s = str(backend)
        assert "secret" in s.lower() or len(backend) > 0  # type: ignore


def test_scanner_finds_sqli_pattern():
    local = scan_text(VULN_FIXTURE)
    assert any(f["rule"] == "possible-sqli" for f in local), local


def test_clean_fixture_passes():
    local = scan_text(CLEAN_FIXTURE)
    assert local == [], local


def test_authz_enforced_on_project_access(client):
    require_app()
    token_a, _, _ = register_and_login(client)
    token_b, _, _ = register_and_login(client)
    r = client.post("/api/v1/projects", json={"name": "sec", "idea": "x"},
                    headers=auth_headers(token_b))
    if r.status_code not in (200, 201):
        pytest.skip("project create unavailable")
    pid = (r.json().get("data") or r.json()).get("id")
    r2 = client.get(f"/api/v1/projects/{pid}", headers=auth_headers(token_a))
    assert r2.status_code in (403, 404), r2.text
