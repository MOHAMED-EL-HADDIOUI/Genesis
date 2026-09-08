"""KNOWLEDGE tests: trace, ADR, memory, timeline, incidents, endpoints, tenancy."""
import json
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from packages.knowledge import adr, incidents, memory, timeline, trace  # noqa: E402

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


def _memdb():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    return conn


def _make_project(client, token, name="know"):
    r = client.post("/api/v1/projects", json={"name": name, "idea": "knowledge base"},
                    headers=auth_headers(token))
    assert r.status_code in (200, 201), r.text
    pid = (r.json().get("data") or r.json()).get("id")
    assert pid
    return pid


# ---------------------------------------------------------------------------
# package-level: trace / adr / memory
# ---------------------------------------------------------------------------

def test_trace_seed_query_answers():
    conn = _memdb()
    items = [
        {"req_id": "REQ-1", "kind": "SPEC", "ref": "spec.md", "parent": ""},
        {"req_id": "REQ-1", "kind": "FILE", "ref": "app.py", "parent": "spec.md"},
        {"req_id": "REQ-1", "kind": "TEST", "ref": "test_app.py", "parent": "app.py"},
        {"req_id": "REQ-1", "kind": "DEPLOY", "ref": "staging", "parent": "app.py"},
    ]
    assert len(trace.seed_trace(conn, "o", "p", items)) == 4
    graph = trace.query(conn, "p", "REQ-1")
    assert len(graph["nodes"]) == 4 and len(graph["edges"]) == 3
    impl = trace.answer_implementation("REQ-1", graph)
    assert "app.py" in impl["files"] and "spec.md" in impl["files"]
    assert trace.answer_tests("REQ-1", graph)["tests"] == ["test_app.py"]
    dep = trace.answer_deployment("REQ-1", lambda rid: {"env": "staging", "req": rid},
                                  graph)
    assert dep["deployment"]["env"] == "staging" and dep["refs"] == ["staging"]
    conn.close()


def test_adr_seed_and_render():
    conn = _memdb()
    rows = adr.seed_default_adrs(conn, "o", "p")
    assert [r["num"] for r in rows] == ["0001", "0002"]
    assert len(adr.seed_default_adrs(conn, "o", "p")) == 2  # idempotent
    md = adr.render_markdown(rows[0])
    assert "0001" in md and "sqlite" in md.lower()
    conn.close()


def test_memory_scopes():
    conn = _memdb()
    memory.put(conn, "k", "global-v", scope="global")
    memory.put(conn, "k", "org-v", scope="org", org="o1")
    memory.put(conn, "k", "proj-v", scope="project", org="o1", project="p1")
    memory.put(conn, "k", "agent-v", scope="agent", org="o1", project="p1",
               agent="coder")
    assert memory.get(conn, "k", scope="global") == "global-v"
    assert memory.get(conn, "k", scope="org", org="o1") == "org-v"
    assert memory.get(conn, "k", scope="project", org="o1", project="p1") == "proj-v"
    assert memory.get(conn, "k", scope="agent", org="o1", project="p1",
                      agent="coder") == "agent-v"
    # isolation: other agent / other project see nothing
    assert memory.get(conn, "k", scope="agent", org="o1", project="p1",
                      agent="other") is None
    assert memory.get(conn, "missing", scope="project", org="o1",
                      project="p1") is None
    assert len(memory.recent(conn, org="o1", project="p1")) >= 3
    conn.close()


def test_incident_package_lifecycle():
    conn = _memdb()
    inc = incidents.open_incident(conn, "o", "p", "outage", severity="high",
                                  evidence="deploy 1 failed")
    assert inc["status"] == "open"
    incidents.add_event(conn, inc["id"], kind="note", message="investigating")
    done = incidents.resolve(conn, inc["id"], diagnosis="bad image",
                             resolution="rolled back")
    assert done["status"] == "resolved" and done["resolved_at"]
    assert len(incidents.list_events(conn, inc["id"])) == 3
    conn.close()


# ---------------------------------------------------------------------------
# API-level: timeline / sbom / builds / vulns / incidents / memory / adrs
# ---------------------------------------------------------------------------

def test_timeline_ordered_and_inclusive(client):
    token, _, _ = register_and_login(client)
    pid = _make_project(client, token)
    h = auth_headers(token)
    client.post(f"/api/v1/projects/{pid}/tests", json={"suite": "unit", "status": "passed"},
                headers=h)
    r = client.post(f"/api/v1/projects/{pid}/incidents", json={"title": "t1 incident"},
                    headers=h)
    assert r.status_code == 201, r.text
    r = client.get(f"/api/v1/projects/{pid}/timeline", headers=h)
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert items, "timeline must include seeded rows"
    kinds = {i["kind"] for i in items}
    assert {"audit", "test", "incident"} <= kinds
    ts = [i["ts"] for i in items]
    assert ts == sorted(ts, reverse=True), "timeline must be newest-first"
    for item in items:
        assert set(item) >= {"ts", "kind", "title", "ref"}


def test_sbom_build_and_persist_endpoints(client):
    token, _, _ = register_and_login(client)
    pid = _make_project(client, token, name="sbom")
    h = auth_headers(token)
    client.post(f"/api/v1/projects/{pid}/files",
                json={"path": "app.py", "content": "import os\nimport requests\n"},
                headers=h)
    r = client.get(f"/api/v1/projects/{pid}/sbom", headers=h)
    assert r.status_code == 200, r.text
    doc = r.json()
    assert doc["format"] == "genesis-sbom-1" and doc["sbom_id"]
    names = {c["name"]: c["source"] for c in doc["components"]}
    assert names.get("requests") == "third-party" and names.get("os") == "stdlib"
    r = client.post(f"/api/v1/projects/{pid}/builds",
                    json={"commit_sha": "abc123", "toolchain": "py3.12",
                          "artifact_hash": "deadbeef"}, headers=h)
    assert r.status_code == 201, r.text
    r = client.get(f"/api/v1/projects/{pid}/builds", headers=h)
    assert r.status_code == 200 and len(r.json()["items"]) == 1


def test_vuln_status_endpoint_and_listing(client):
    token, _, _ = register_and_login(client)
    pid = _make_project(client, token, name="vuln")
    h = auth_headers(token)
    r = client.post(f"/api/v1/projects/{pid}/issues",
                    json={"title": "xss in search", "severity": "high"}, headers=h)
    assert r.status_code == 201, r.text
    iid = r.json()["id"]
    r = client.get(f"/api/v1/projects/{pid}/vulns", headers=h)
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert any(i["id"] == iid for i in items)
    first = next(i for i in items if i["id"] == iid)
    assert set(first) >= {"severity", "source", "confidence", "evidence",
                          "artifact", "cve", "remediation", "status"}
    for nxt in ("accepted", "fixed"):
        r = client.post(f"/api/v1/projects/{pid}/vulns/{iid}/status",
                        json={"status": nxt}, headers=h)
        assert r.status_code == 200 and r.json()["status"] == nxt, r.text
    r = client.post(f"/api/v1/projects/{pid}/vulns/{iid}/status",
                    json={"status": "nope"}, headers=h)
    assert r.status_code == 422


def test_incident_from_deployment_hook(client):
    token, _, _ = register_and_login(client)
    pid = _make_project(client, token, name="inchk")
    h = auth_headers(token)
    r = client.post(f"/api/v1/projects/{pid}/deployments",
                    json={"environment": "staging", "status": "failed",
                          "version": "v0.9"}, headers=h)
    assert r.status_code == 201, r.text
    dep_id = r.json()["id"]
    r = client.post(f"/api/v1/projects/{pid}/incidents/from-deployment",
                    json={"deployment_id": dep_id}, headers=h)
    assert r.status_code == 201, r.text
    inc_id = r.json()["id"]
    assert r.json()["status"] == "open"
    r = client.post(f"/api/v1/projects/{pid}/incidents/{inc_id}/resolve",
                    json={"diagnosis": "bad health check",
                          "resolution": "rolled back"}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "resolved", r.text
    # healthy deployments must NOT open incidents
    r = client.post(f"/api/v1/projects/{pid}/deployments",
                    json={"environment": "staging", "status": "healthy"}, headers=h)
    healthy_id = r.json()["id"]
    r = client.post(f"/api/v1/projects/{pid}/incidents/from-deployment",
                    json={"deployment_id": healthy_id}, headers=h)
    assert r.status_code == 409, r.text
    # timeline shows the incident
    kinds = {i["kind"] for i in
             client.get(f"/api/v1/projects/{pid}/timeline", headers=h).json()["items"]}
    assert "incident" in kinds


def test_trace_adr_memory_endpoints(client):
    token, _, _ = register_and_login(client)
    pid = _make_project(client, token, name="tam")
    h = auth_headers(token)
    r = client.post(f"/api/v1/projects/{pid}/trace", json={"items": [
        {"req_id": "REQ-9", "kind": "FILE", "ref": "app.py", "parent": ""},
        {"req_id": "REQ-9", "kind": "TEST", "ref": "test_app.py", "parent": "app.py"},
    ]}, headers=h)
    assert r.status_code == 201 and r.json()["seeded"] == 2, r.text
    r = client.get(f"/api/v1/projects/{pid}/trace", params={"req": "REQ-9"},
                   headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["implementation"]["files"] == ["app.py"]
    assert body["tests"]["tests"] == ["test_app.py"]
    r = client.post(f"/api/v1/projects/{pid}/adrs/seed", headers=h)
    assert r.status_code == 201 and len(r.json()["items"]) == 2, r.text
    r = client.post(f"/api/v1/projects/{pid}/adrs",
                    json={"title": "Pick retry policy", "decision": "3 retries"},
                    headers=h)
    assert r.status_code == 201 and r.json()["num"] == "0003", r.text
    r = client.get(f"/api/v1/projects/{pid}/adrs", headers=h)
    assert len(r.json()["items"]) == 3
    r = client.get(f"/api/v1/projects/{pid}/adrs/0001/markdown", headers=h)
    assert r.status_code == 200 and "0001" in r.json()["markdown"], r.text
    r = client.post(f"/api/v1/projects/{pid}/memory",
                    json={"scope": "project", "key": "style", "value": "terse"},
                    headers=h)
    assert r.status_code == 201, r.text
    r = client.get(f"/api/v1/projects/{pid}/memory",
                   params={"scope": "project", "key": "style"}, headers=h)
    assert r.status_code == 200 and r.json()["value"] == "terse", r.text


def test_cross_tenant_blocked_on_knowledge(client):
    token_a, _, _ = register_and_login(client)
    token_b, _, _ = register_and_login(client)
    pid = _make_project(client, token_a, name="tenant")
    hb = auth_headers(token_b)
    for method, path in (
        ("get", f"/api/v1/projects/{pid}/timeline"),
        ("get", f"/api/v1/projects/{pid}/trace"),
        ("get", f"/api/v1/projects/{pid}/adrs"),
        ("get", f"/api/v1/projects/{pid}/sbom"),
        ("get", f"/api/v1/projects/{pid}/builds"),
        ("get", f"/api/v1/projects/{pid}/memory"),
        ("get", f"/api/v1/projects/{pid}/vulns"),
        ("get", f"/api/v1/projects/{pid}/incidents"),
    ):
        r = client.request(method, path, headers=hb)
        assert r.status_code in (403, 404), (path, r.status_code, r.text)
