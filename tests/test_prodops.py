"""PRODOPS (v0.4 C6) tests: slos, canary, risk, migrations, backups,
releases/evidence, lifecycle, debt, quality, quotas, postmortems, tenancy."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.conftest import auth_headers, register_and_login  # noqa: E402

SECTIONS = ["Summary", "Timeline", "Impact", "Root Cause",
            "Contributing Factors", "Detection", "Response",
            "Resolution", "Action Items", "Lessons Learned"]

EVIDENCE_KEYS = ["version", "changelog", "artifacts", "sbom", "hashes",
                 "deployments", "health", "approvals", "rollback",
                 "scorecard"]

DUP_BLOCK = """def shared_helper_a():
    x = compute_value_one()
    y = transform_value_two(x)
    z = aggregate_result_three(y)
    w = finalize_output_four(z)
    return persist_result_five(w)
"""


def _make_project(client, token, name="prodops"):
    r = client.post("/api/v1/projects", json={"name": name, "idea": "prodops"},
                    headers=auth_headers(token))
    assert r.status_code in (200, 201), r.text
    pid = (r.json().get("data") or r.json()).get("id")
    assert pid
    return pid


def _seed_files(pid, org_id, files):
    from genesis_api import db as dbmod
    with dbmod.get_db() as conn:
        for path, content in files:
            conn.execute(
                "INSERT INTO files(id, org_id, project_id, path, content_hash,"
                " size_bytes, mime, content_text, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, '', ?, 'text/plain', ?, ?, ?)",
                (dbmod.gen_id(), org_id, pid, path, len(content),
                 content, dbmod.now_iso(), dbmod.now_iso()))


def _org_of(client, token):
    from genesis_api import db as dbmod
    from genesis_api.security import verify_token
    uid = verify_token(token)["sub"]
    with dbmod.get_db() as conn:
        row = conn.execute("SELECT org_id FROM users WHERE id = ?",
                           (uid,)).fetchone()
        return str(row["org_id"])


def test_slo_breach_detect(client):
    token, _, _ = register_and_login(client)
    pid = _make_project(client, token)
    r = client.post(f"/api/v1/projects/{pid}/slos",
                    json={"name": "api", "availability": 99.9,
                          "latency_p95_ms": 500, "error_rate": 0.01},
                    headers=auth_headers(token))
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    r = client.post(f"/api/v1/projects/{pid}/slos/{sid}/evaluate",
                    json={"measurements": {"availability": 99.0,
                                           "latency_p95": 900,
                                           "error_rate": 0.05}},
                    headers=auth_headers(token))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["met"] is False
    assert {b["metric"] for b in body["breaches"]} == {
        "availability", "latency_p95", "error_rate"}
    r = client.post(f"/api/v1/projects/{pid}/slos/{sid}/evaluate",
                    json={"measurements": {"availability": 99.99,
                                           "latency_p95": 100,
                                           "error_rate": 0.001}},
                    headers=auth_headers(token))
    assert r.json()["met"] is True


def test_canary_abort_on_latency_regression(client):
    token, _, _ = register_and_login(client)
    pid = _make_project(client, token, name="canary")
    r = client.post(f"/api/v1/projects/{pid}/deployments/advanced",
                    json={"strategy": "canary", "environment": "staging"},
                    headers=auth_headers(token))
    assert r.status_code == 201, r.text
    dep = r.json()["id"]
    r = client.post(f"/api/v1/projects/{pid}/canary/advance",
                    json={"deployment_id": dep,
                          "metrics": {"error_rate": 0.001,
                                      "latency_p95": 100, "health": "ok"}},
                    headers=auth_headers(token))
    assert r.status_code == 200, r.text
    assert r.json()["verdict"] == "pass"
    r = client.post(f"/api/v1/projects/{pid}/canary/advance",
                    json={"deployment_id": dep,
                          "metrics": {"error_rate": 0.002,
                                      "latency_p95": 500, "health": "ok"}},
                    headers=auth_headers(token))
    assert r.status_code == 200, r.text
    assert r.json()["verdict"] == "abort"
    assert r.json()["rolled_back"] is True
    from genesis_api import db as dbmod
    with dbmod.get_db() as conn:
        n = conn.execute("SELECT COUNT(*) FROM canary_checks"
                         " WHERE deployment_id = ?", (dep,)).fetchone()[0]
        assert int(n) == 2
        dep_row = conn.execute("SELECT status FROM deployments WHERE id = ?",
                               (dep,)).fetchone()
        assert str(dep_row[0]) == "rolled_back"


def test_risk_band_thresholds(client):
    token, _, _ = register_and_login(client)
    pid = _make_project(client, token, name="risk")
    r = client.post(f"/api/v1/projects/{pid}/risk-score",
                    json={"change": {"files": ["a.py"], "test_conf": 0.9,
                                     "agent_conf": 0.9}},
                    headers=auth_headers(token))
    assert r.status_code == 200, r.text
    low = r.json()
    assert low["band"] == "low" and low["approval_required"] is False
    big = {"files": [f"f{i}.py" for i in range(30)],
           "services": ["a", "b", "c"], "sensitive": True,
           "migration": True, "incident_rate": 0.5,
           "test_conf": 0.0, "agent_conf": 0.0}
    r = client.post(f"/api/v1/projects/{pid}/risk-score",
                    json={"change": big}, headers=auth_headers(token))
    assert r.status_code == 200, r.text
    hi = r.json()
    assert hi["band"] in ("high", "critical")
    assert hi["approval_required"] is True
    assert hi.get("approval_id")


def test_migration_drop_requires_approval(client):
    token, _, _ = register_and_login(client)
    pid = _make_project(client, token, name="mig")
    r = client.post(f"/api/v1/projects/{pid}/migrations/analyze",
                    json={"sql": "DROP TABLE users;"},
                    headers=auth_headers(token))
    assert r.status_code == 200, r.text
    body = r.json()
    assert any(d["kind"] == "drop" for d in body["dangers"])
    assert body["approval_required"] is True
    assert body["reversible"] is False


def test_backup_restore_verified(client, tmp_path):
    token, _, _ = register_and_login(client)
    pid = _make_project(client, token, name="bak")
    _seed_files(pid, _org_of(client, token),
                [("app.py", "print('hi')\n")])
    r = client.post(f"/api/v1/projects/{pid}/backups", json={"kind": "test"},
                    headers=auth_headers(token))
    assert r.status_code == 201, r.text
    bid = r.json()["id"]
    dest = str(tmp_path / "restored")
    r = client.post(f"/api/v1/projects/{pid}/backups/{bid}/restore-test",
                    json={"dest": dest}, headers=auth_headers(token))
    assert r.status_code == 200, r.text
    assert r.json()["verified_at"]
    assert (Path(dest) / "app.py").read_text() == "print('hi')\n"
    from genesis_api import db as dbmod
    with dbmod.get_db() as conn:
        row = conn.execute("SELECT verified_at FROM backups WHERE id = ?",
                           (bid,)).fetchone()
        assert row and str(row[0])


def test_release_evidence_ten_keys(client):
    token, _, _ = register_and_login(client)
    pid = _make_project(client, token, name="rel")
    r = client.post(f"/api/v1/projects/{pid}/releases",
                    json={"bump": "minor", "changelog": "test release"},
                    headers=auth_headers(token))
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    assert r.json()["version"] == "v0.1.0"
    assert r.json()["status"] == "draft"
    r = client.post(f"/api/v1/projects/{pid}/releases/{rid}/publish",
                    headers=auth_headers(token))
    assert r.status_code == 200 and r.json()["status"] == "published"
    r = client.get(f"/api/v1/projects/{pid}/releases/{rid}/evidence",
                   headers=auth_headers(token))
    assert r.status_code == 200, r.text
    ev = r.json()["evidence"]
    assert all(k in ev for k in EVIDENCE_KEYS), \
        f"missing: {[k for k in EVIDENCE_KEYS if k not in ev]}"


def test_lifecycle_order_enforced(client):
    token, _, _ = register_and_login(client)
    pid = _make_project(client, token, name="life")
    r = client.post(f"/api/v1/projects/{pid}/lifecycle",
                    json={"stage": "production"},
                    headers=auth_headers(token))
    assert r.status_code in (400, 409, 422), r.text
    r = client.post(f"/api/v1/projects/{pid}/lifecycle",
                    json={"stage": "review"}, headers=auth_headers(token))
    assert r.status_code == 200 and r.json()["to"] == "review"
    r = client.post(f"/api/v1/projects/{pid}/lifecycle",
                    json={"stage": "production"},
                    headers=auth_headers(token))
    assert r.status_code in (400, 409, 422)  # staging skipped


def test_debt_finds_duplicate_and_untested(client):
    token, _, _ = register_and_login(client)
    pid = _make_project(client, token, name="debt")
    _seed_files(pid, _org_of(client, token), [
        ("svc_a.py", DUP_BLOCK + "\ndef alpha():\n    return 1\n"),
        ("svc_b.py", DUP_BLOCK + "\ndef beta():\n    return 2\n"),
        ("test_svc_a.py", "def test_alpha():\n    assert True\n"),
    ])
    r = client.get(f"/api/v1/projects/{pid}/debt",
                   headers=auth_headers(token))
    assert r.status_code == 200, r.text
    kinds = {b["kind"] for b in r.json()["backlog"]}
    assert "duplicate" in kinds and "untested" in kinds
    r = client.get(f"/api/v1/projects/{pid}/health-index",
                   headers=auth_headers(token))
    assert r.status_code == 200
    assert "overall" in r.json()["health"]


def test_quality_score_range(client):
    token, _, _ = register_and_login(client)
    pid = _make_project(client, token, name="qual")
    r = client.get(f"/api/v1/projects/{pid}/quality/code-agent",
                   headers=auth_headers(token))
    assert r.status_code == 200, r.text
    score = r.json()["quality"]["score"]
    assert 0 <= score <= 100


def test_quota_block_402(client):
    token, _, _ = register_and_login(client)
    pid = _make_project(client, token, name="quota")
    r = client.post(f"/api/v1/projects/{pid}/quotas",
                    json={"kind": "llm", "limit_value": 5},
                    headers=auth_headers(token))
    assert r.status_code == 201, r.text
    r = client.post(f"/api/v1/projects/{pid}/quotas/check",
                    json={"kind": "llm", "amount": 3},
                    headers=auth_headers(token))
    assert r.status_code == 200 and r.json()["allowed"] is True
    r = client.post(f"/api/v1/projects/{pid}/quotas/check",
                    json={"kind": "llm", "amount": 3},
                    headers=auth_headers(token))
    assert r.status_code == 402, r.text


def test_postmortem_ten_sections(client):
    token, _, _ = register_and_login(client)
    pid = _make_project(client, token, name="pm")
    r = client.post(f"/api/v1/projects/{pid}/incidents",
                    json={"title": "outage", "severity": "high"},
                    headers=auth_headers(token))
    assert r.status_code == 201, r.text
    iid = r.json()["id"]
    r = client.post(f"/api/v1/projects/{pid}/incidents/{iid}/postmortem",
                    json={"root_cause": "bad deploy"},
                    headers=auth_headers(token))
    assert r.status_code == 201, r.text
    doc = r.json()["doc"]
    assert all(f"## {s}" in doc for s in SECTIONS), doc[:500]


def test_cross_tenant_blocked(client):
    token_a, _, _ = register_and_login(client)
    token_b, _, _ = register_and_login(client)
    pid = _make_project(client, token_a, name="xTenant")
    for path in (f"/api/v1/projects/{pid}/debt",
                 f"/api/v1/projects/{pid}/slos",
                 f"/api/v1/projects/{pid}/quotas"):
        r = client.get(path, headers=auth_headers(token_b))
        assert r.status_code == 403, f"{path}: {r.status_code} {r.text}"
