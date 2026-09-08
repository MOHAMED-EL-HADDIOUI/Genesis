"""Governance workstream B2: policies, tool gateway, runtime, approvals, budget."""
import json
import uuid

import pytest

from tests.conftest import auth_headers, register_and_login


def _make_project(client, token, name=None):
    name = name or f"gov-{uuid.uuid4().hex[:6]}"
    r = client.post("/api/v1/projects", json={"name": name}, headers=auth_headers(token))
    assert r.status_code == 201, f"project create failed: {r.status_code} {r.text}"
    return r.json()


def _db():
    from genesis_api import db as dbmod

    return dbmod


# ---------------------------------------------------------------------------
# policies
# ---------------------------------------------------------------------------

def test_policy_defaults_seeded(client):
    token, _, _ = register_and_login(client)
    r = client.get("/api/v1/org/policies", headers=auth_headers(token))
    assert r.status_code == 200, r.text
    body = r.json()
    names = [p["name"] for p in body["items"]]
    assert "genesis-defaults" in names
    defaults = next(p for p in body["items"] if p["name"] == "genesis-defaults")
    rules = defaults["rules"]
    assert rules["deployment"]["production"]["require_approval"] is True
    assert rules["deployment"]["block_on_critical"] is True
    assert rules["code"]["max_changed_files_without_approval"] == 20
    assert rules["agents"]["shell"]["production"] is False


def test_policy_crud(client):
    token, _, _ = register_and_login(client)
    h = auth_headers(token)
    r = client.post("/api/v1/org/policies",
                    json={"name": "team-guard", "rules": {"code": {"max_changed_files_without_approval": 5}}}, headers=h)
    assert r.status_code == 201, r.text
    assert r.json()["rules"]["code"]["max_changed_files_without_approval"] == 5

    r = client.put("/api/v1/org/policies/team-guard",
                   json={"rules": {"code": {"max_changed_files_without_approval": 7}}}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["rules"]["code"]["max_changed_files_without_approval"] == 7

    r = client.get("/api/v1/org/policies", headers=h)
    assert "team-guard" in [p["name"] for p in r.json()["items"]]

    r = client.delete("/api/v1/org/policies/team-guard", headers=h)
    assert r.status_code == 204, r.text
    r = client.get("/api/v1/org/policies", headers=h)
    assert "team-guard" not in [p["name"] for p in r.json()["items"]]


# ---------------------------------------------------------------------------
# tool gateway (direct)
# ---------------------------------------------------------------------------

def test_tool_gateway_allow_and_row_written(client):
    token, _, _ = register_and_login(client)
    proj = _make_project(client, token)
    dbmod = _db()
    from packages.runtime.gateway import ToolGateway

    with dbmod.get_db() as conn:
        prow = conn.execute("SELECT org_id FROM projects WHERE id = ?", (proj["id"],)).fetchone()
        org_id = prow["org_id"]
        result = ToolGateway.call(
            conn, "planner", proj["id"], "wf-1", "task-1", "search",
            {"query": "health"}, lambda a: {"hits": ["a"], "ok": True}, org_id=org_id)
        assert result == {"hits": ["a"], "ok": True}
        row = conn.execute(
            "SELECT * FROM tool_calls WHERE project_id = ? AND tool = 'search'", (proj["id"],)
        ).fetchone()
        assert row is not None
        assert row["status"] == "ok"
        assert row["agent"] == "planner"
        assert json.loads(row["args_json"]) == {"query": "health"}


def test_tool_gateway_deny_registry_and_policy(client):
    token, _, _ = register_and_login(client)
    proj = _make_project(client, token)
    dbmod = _db()
    from packages.runtime.gateway import ToolGateway, ToolDeniedError

    with dbmod.get_db() as conn:
        prow = conn.execute("SELECT org_id FROM projects WHERE id = ?", (proj["id"],)).fetchone()
        org_id = prow["org_id"]
        # planner may not use shell (registry gate)
        with pytest.raises(PermissionError):
            ToolGateway.call(conn, "planner", proj["id"], "", "", "shell",
                             {}, lambda a: {"ok": True}, org_id=org_id)
        # backend_dev may use shell, but not in production (policy gate)
        with pytest.raises(ToolDeniedError):
            ToolGateway.call(conn, "backend_dev", proj["id"], "", "", "shell",
                             {"environment": "production"}, lambda a: {"ok": True}, org_id=org_id)
        denied = conn.execute(
            "SELECT COUNT(*) AS n FROM tool_calls WHERE project_id = ? AND status = 'denied'",
            (proj["id"],)).fetchone()
        assert int(denied["n"]) == 2


# ---------------------------------------------------------------------------
# runtime (direct)
# ---------------------------------------------------------------------------

def test_runtime_run_persists_run_and_eval(client):
    token, _, _ = register_and_login(client)
    proj = _make_project(client, token)
    dbmod = _db()
    from packages.runtime.prompts import ensure_prompt_versions
    from packages.runtime.runtime import AgentRuntime

    with dbmod.get_db() as conn:
        prow = conn.execute("SELECT org_id FROM projects WHERE id = ?", (proj["id"],)).fetchone()
        org_id = prow["org_id"]
        seeded = ensure_prompt_versions(conn)
        assert seeded >= 22
        out = AgentRuntime.run(conn, org_id, proj["id"], "wf-1", "task-1",
                               "planner", {"task": "plan the thing", "tests_pass": True})
        assert out["status"] == "completed"
        assert out["prompt_version"] == "1.0"
        run = conn.execute("SELECT * FROM agent_runs WHERE id = ?", (out["run_id"],)).fetchone()
        assert run is not None
        assert run["prompt_version"] == "1.0"
        assert run["status"] == "completed"
        ev = conn.execute("SELECT * FROM agent_evals WHERE agent_run_id = ?", (out["run_id"],)).fetchone()
        assert ev is not None
        assert float(ev["correctness"]) == 1.0
        assert ev["agent"] == "planner"

    # evals endpoint exposes the row
    r = client.get(f"/api/v1/projects/{proj['id']}/evals", headers=auth_headers(token))
    assert r.status_code == 200, r.text
    assert len(r.json()["items"]) >= 1


def test_runtime_unknown_agent_raises(client):
    token, _, _ = register_and_login(client)
    proj = _make_project(client, token)
    dbmod = _db()
    from packages.runtime.runtime import AgentRuntime

    with dbmod.get_db() as conn:
        prow = conn.execute("SELECT org_id FROM projects WHERE id = ?", (proj["id"],)).fetchone()
        with pytest.raises(KeyError):
            AgentRuntime.run(conn, prow["org_id"], proj["id"], "", "", "nope_agent", {"task": "x"})


# ---------------------------------------------------------------------------
# approvals + promotion gate
# ---------------------------------------------------------------------------

def _make_deployment(client, token, pid, env="staging"):
    r = client.post(f"/api/v1/projects/{pid}/deployments", json={"environment": env},
                    headers=auth_headers(token))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_promote_without_approval_returns_202(client):
    token, _, _ = register_and_login(client)
    proj = _make_project(client, token)
    dep = _make_deployment(client, token, proj["id"])
    r = client.post(f"/api/v1/projects/{proj['id']}/promote",
                    json={"deployment_id": dep, "to": "production"},
                    headers=auth_headers(token))
    assert r.status_code == 202, r.text
    body = r.json()
    assert body.get("approval_required") is True
    assert body.get("approval_id")


def test_approval_request_approve_promote_succeeds(client):
    token, _, _ = register_and_login(client)
    h = auth_headers(token)
    proj = _make_project(client, token)
    dep = _make_deployment(client, token, proj["id"])

    r = client.post(f"/api/v1/projects/{proj['id']}/promote",
                    json={"deployment_id": dep, "to": "production"}, headers=h)
    assert r.status_code == 202, r.text
    approval_id = r.json()["approval_id"]

    r = client.get(f"/api/v1/projects/{proj['id']}/approvals", headers=h)
    assert r.status_code == 200, r.text
    assert any(a["id"] == approval_id and a["decision"] == "pending" for a in r.json()["items"])

    r = client.post(f"/api/v1/projects/{proj['id']}/approvals/{approval_id}/decide",
                    json={"approve": True}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["decision"] == "approved"
    assert r.json()["approver"]

    r = client.post(f"/api/v1/projects/{proj['id']}/promote",
                    json={"deployment_id": dep, "to": "production"}, headers=h)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["environment"] == "production"
    assert body["status"] == "healthy"


# ---------------------------------------------------------------------------
# budget
# ---------------------------------------------------------------------------

def _set_budget_and_usage(client, token, proj, limit, costs):
    dbmod = _db()
    with dbmod.get_db() as conn:
        prow = conn.execute("SELECT org_id FROM projects WHERE id = ?", (proj["id"],)).fetchone()
        org_id = prow["org_id"]
        conn.execute(
            "INSERT OR REPLACE INTO budgets(id, org_id, project_id, period, limit_usd,"
            " spent_usd, created_at, updated_at) VALUES (?, ?, ?, 'monthly', ?, 0, ?, ?)",
            (dbmod.gen_id(), org_id, proj["id"], float(limit),
             dbmod.now_iso(), dbmod.now_iso()))
        for c in costs:
            conn.execute(
                "INSERT INTO model_usage(id, org_id, project_id, model, cost_usd, created_at)"
                " VALUES (?, ?, ?, 'test-model', ?, ?)",
                (dbmod.gen_id(), org_id, proj["id"], float(c), dbmod.now_iso()))
    return org_id


def test_budget_warn_block_transitions_and_402(client):
    token, _, _ = register_and_login(client)
    h = auth_headers(token)
    proj = _make_project(client, token)

    _set_budget_and_usage(client, token, proj, 10.0, [5.0])
    r = client.get(f"/api/v1/projects/{proj['id']}/budget", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "ok"

    _set_budget_and_usage(client, token, proj, 10.0, [3.5])  # spent 8.5
    r = client.get(f"/api/v1/projects/{proj['id']}/budget", headers=h)
    assert r.json()["state"] == "warn", r.text
    assert r.json()["pct"] == pytest.approx(0.85)

    _set_budget_and_usage(client, token, proj, 10.0, [2.0])  # spent 10.5
    r = client.get(f"/api/v1/projects/{proj['id']}/budget", headers=h)
    assert r.json()["state"] == "blocked", r.text

    # advanced deployment creation is blocked at 402
    r = client.post(f"/api/v1/projects/{proj['id']}/deployments/advanced",
                    json={"strategy": "rolling"}, headers=h)
    assert r.status_code == 402, r.text
    assert "budget_exceeded" in r.text


def test_check_budget_direct(client):
    token, _, _ = register_and_login(client)
    proj = _make_project(client, token)
    _set_budget_and_usage(client, token, proj, 4.0, [1.0])
    dbmod = _db()
    from packages.runtime.budget import check_budget

    with dbmod.get_db() as conn:
        prow = conn.execute("SELECT org_id FROM projects WHERE id = ?", (proj["id"],)).fetchone()
        state = check_budget(conn, prow["org_id"], proj["id"])
    assert state["spent"] == pytest.approx(1.0)
    assert state["limit"] == pytest.approx(4.0)
    assert state["state"] == "ok"


# ---------------------------------------------------------------------------
# cross-tenant isolation
# ---------------------------------------------------------------------------

def test_cross_tenant_blocked(client):
    token_a, _, _ = register_and_login(client)
    token_b, _, _ = register_and_login(client)
    proj = _make_project(client, token_a)
    hb = auth_headers(token_b)
    pid = proj["id"]

    r = client.get(f"/api/v1/projects/{pid}/approvals", headers=hb)
    assert r.status_code in (403, 404), r.text
    r = client.get(f"/api/v1/projects/{pid}/budget", headers=hb)
    assert r.status_code in (403, 404), r.text
    r = client.get(f"/api/v1/projects/{pid}/evals", headers=hb)
    assert r.status_code in (403, 404), r.text
    r = client.post(f"/api/v1/projects/{pid}/approvals",
                    json={"kind": "general", "title": "x"}, headers=hb)
    assert r.status_code in (403, 404), r.text
    r = client.post(f"/api/v1/projects/{pid}/promote",
                    json={"deployment_id": "d", "to": "production"}, headers=hb)
    assert r.status_code in (403, 404), r.text
    r = client.get("/api/v1/org/policies", headers=hb)
    assert r.status_code == 200  # own org policies still visible
