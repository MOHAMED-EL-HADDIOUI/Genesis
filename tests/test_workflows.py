"""Durable workflow engine (v0.3 B1) tests.

API tests use the FastAPI TestClient (``tests/conftest.py``); the
resume-after-restart and DLQ tests drive ``packages.workflow`` directly
against a tmp SQLite file with a fresh ``WorkflowEngine`` per phase.
"""
import sys
from pathlib import Path

import pytest

from .conftest import auth_headers, register_and_login, require_app

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "packages"
if str(PKG) not in sys.path:
    sys.path.insert(0, str(PKG))

from workflow.engine import WorkflowEngine  # noqa: E402
from workflow.graph import DependencyResolver, TaskGraph  # noqa: E402


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _fresh_rate_limit():
    """Reset the in-memory auth limiter so full-suite runs stay hermetic.

    The API rate-limits /register per IP (30/min); every TestClient shares
    one IP, so a large suite exhausts the budget process-wide. Clearing the
    hit log here keeps this module independent of execution order without
    touching any existing files.
    """
    try:
        from genesis_api.routers import auth as authmod  # type: ignore

        authmod._hits.clear()
    except Exception:
        pass
    yield
    try:
        from genesis_api.routers import auth as authmod  # type: ignore

        authmod._hits.clear()
    except Exception:
        pass

def _mk_project(client, headers, name="wfproj"):
    r = client.post("/api/v1/projects", json={"name": name}, headers=headers)
    assert r.status_code in (200, 201), r.text
    body = r.json()
    return (body.get("data") or body).get("id")


DAG = {"kind": "factory", "tasks": [
    {"id": "arch", "agent": "arch-agent", "title": "Architecture"},
    {"id": "db", "agent": "db-agent", "title": "DB schema", "deps": ["arch"]},
    {"id": "api", "agent": "api-agent", "title": "API", "deps": ["arch"]},
]}


def _seed_project(db_path, org_id="org-1", project_id="proj-1"):
    """Engine-level tests bypass the API: stub the FK parent rows."""
    from genesis_api import db as dbmod

    with dbmod.get_db(str(db_path)) as conn:
        now = dbmod.now_iso()
        conn.execute("INSERT OR IGNORE INTO orgs(id, name, slug, plan, created_at, updated_at)"
                     " VALUES (?, 't', ?, 'free', ?, ?)", (org_id, f"slug-{org_id}", now, now))
        conn.execute("INSERT OR IGNORE INTO projects(id, org_id, key, name, description,"
                     " state, current_phase, config_json, created_at, updated_at)"
                     " VALUES (?, ?, ?, 't', '', 'draft', 'draft', '{}', ?, ?)",
                     (project_id, org_id, f"k-{project_id}", now, now))


# ---------------------------------------------------------------------------
# API: create + start DAG
# ---------------------------------------------------------------------------

def test_create_and_start_dag(client):
    require_app()
    token, _, _ = register_and_login(client)
    h = auth_headers(token)
    pid = _mk_project(client, h)

    r = client.post(f"/api/v1/projects/{pid}/workflows", json=DAG, headers=h)
    assert r.status_code in (200, 201), r.text
    body = r.json()
    assert body["status"] == "PENDING"
    assert len(body["tasks"]) == 3
    assert body["levels"] == [["arch"], ["db", "api"]]
    wid = body["id"]

    s = client.post(f"/api/v1/projects/{pid}/workflows/{wid}/start", json={}, headers=h)
    assert s.status_code == 200, s.text
    started = s.json()
    by_id = {t["id"]: t for t in started["tasks"]}
    assert all(by_id[tid]["status"] == "COMPLETED" for tid in ("arch", "db", "api")), s.text
    assert started["status"] == "COMPLETED"

    g = client.get(f"/api/v1/projects/{pid}/workflows/{wid}", headers=h)
    assert g.status_code == 200, g.text
    assert g.json()["levels"] == [["arch"], ["db", "api"]]
    # checkpoint records level parallelism
    assert g.json()["checkpoint"]["parallelism"] == [1, 2]

    li = client.get(f"/api/v1/projects/{pid}/workflows", headers=h)
    assert li.status_code == 200, li.text
    assert li.json()["total"] >= 1


def test_cycle_rejected(client):
    require_app()
    token, _, _ = register_and_login(client)
    h = auth_headers(token)
    pid = _mk_project(client, h)
    r = client.post(f"/api/v1/projects/{pid}/workflows", json={"kind": "factory", "tasks": [
        {"id": "a", "agent": "x", "title": "A", "deps": ["b"]},
        {"id": "b", "agent": "x", "title": "B", "deps": ["a"]},
    ]}, headers=h)
    assert r.status_code in (400, 422), r.text


def test_retry_failed_task(client):
    require_app()
    token, _, _ = register_and_login(client)
    h = auth_headers(token)
    pid = _mk_project(client, h, name="retryproj")
    r = client.post(f"/api/v1/projects/{pid}/workflows", json={"kind": "factory", "tasks": [
        {"id": "solo", "agent": "x", "title": "Solo"},
    ]}, headers=h)
    assert r.status_code in (200, 201), r.text
    wid = r.json()["id"]
    tid = r.json()["tasks"][0]["id"]

    # Inject a failure directly (default API handler always succeeds).
    from genesis_api import db as dbmod
    with dbmod.get_db() as conn:
        conn.execute("UPDATE wf_tasks SET status='FAILED', attempt=1,"
                     " error_json='{\"error\":\"boom\"}' WHERE id=?", (tid,))
        conn.execute("UPDATE wf_workflows SET status='FAILED' WHERE id=?", (wid,))

    rr = client.post(f"/api/v1/projects/{pid}/workflows/{wid}/retry",
                     json={"task_id": tid}, headers=h)
    assert rr.status_code == 200, rr.text
    by_id = {t["id"]: t for t in rr.json()["tasks"]}
    assert by_id[tid]["status"] == "COMPLETED", rr.text


def test_cancel_workflow(client):
    require_app()
    token, _, _ = register_and_login(client)
    h = auth_headers(token)
    pid = _mk_project(client, h, name="cancelproj")
    r = client.post(f"/api/v1/projects/{pid}/workflows", json=DAG, headers=h)
    assert r.status_code in (200, 201), r.text
    wid = r.json()["id"]
    c = client.post(f"/api/v1/projects/{pid}/workflows/{wid}/cancel", json={}, headers=h)
    assert c.status_code == 200, c.text
    assert c.json()["status"] == "CANCELLED"
    assert all(t["status"] == "CANCELLED" for t in c.json()["tasks"]), c.text


def test_cross_tenant_blocked(client):
    require_app()
    token_a, _, _ = register_and_login(client)
    token_b, _, _ = register_and_login(client)
    ha, hb = auth_headers(token_a), auth_headers(token_b)
    pid = _mk_project(client, ha, name="tenantproj")
    r = client.post(f"/api/v1/projects/{pid}/workflows", json=DAG, headers=ha)
    assert r.status_code in (200, 201), r.text
    wid = r.json()["id"]
    g = client.get(f"/api/v1/projects/{pid}/workflows/{wid}", headers=hb)
    assert g.status_code in (403, 404), g.text
    li = client.get(f"/api/v1/projects/{pid}/workflows", headers=hb)
    assert li.status_code in (403, 404), li.text


# ---------------------------------------------------------------------------
# Engine-level: resume after restart, DLQ, graph units
# ---------------------------------------------------------------------------

def test_resume_after_restart(tmp_path):
    from genesis_api import db as dbmod

    dbfile = tmp_path / "resume.db"
    dbmod.init_db(str(dbfile))
    _seed_project(dbfile)

    calls: dict[str, int] = {}

    def flaky(task):
        calls[task["id"]] = calls.get(task["id"], 0) + 1
        if task["id"] == "b" and calls["b"] == 1:
            raise RuntimeError("boom once")
        return {"ok": True}

    e1 = WorkflowEngine(db=str(dbfile))
    g = TaskGraph()
    g.add_task("a", agent="arch", title="A")
    g.add_task("b", agent="api", title="B", deps=["a"], max_attempts=3)
    wf = e1.create("proj-1", "org-1", g, kind="test")
    assert wf["status"] == "PENDING"
    mid = e1.start(wf["id"], handler=flaky)
    by_id = {t["id"]: t for t in mid["tasks"]}
    assert by_id["a"]["status"] == "COMPLETED"
    assert by_id["b"]["status"] == "RETRYING"

    # "Restart": brand-new engine instance, same DB file.
    e2 = WorkflowEngine(db=str(dbfile))
    out = e2.resume(wf["id"], handler=flaky)
    done = {t["id"]: t for t in out["tasks"]}
    assert done["a"]["status"] == "COMPLETED"
    assert done["b"]["status"] == "COMPLETED"
    assert out["status"] == "COMPLETED"
    # 'a' was NOT rerun: single attempt, single handler call.
    assert done["a"]["attempt"] == 1, done["a"]
    assert calls["a"] == 1, calls
    assert done["b"]["attempt"] == 2, done["b"]


def test_dlq_after_max_attempts(tmp_path):
    from genesis_api import db as dbmod

    dbfile = tmp_path / "dlq.db"
    dbmod.init_db(str(dbfile))
    _seed_project(dbfile)

    def always_fail(task):
        raise RuntimeError("always")

    eng = WorkflowEngine(db=str(dbfile))
    g = TaskGraph()
    g.add_task("doomed", agent="x", title="Doomed", max_attempts=1)
    wf = eng.create("proj-1", "org-1", g, kind="test")
    out = eng.start(wf["id"], handler=always_fail)
    by_id = {t["id"]: t for t in out["tasks"]}
    assert by_id["doomed"]["status"] == "FAILED"
    assert out["status"] == "FAILED"
    dlq = eng.dlq(wf["id"])
    assert [t["id"] for t in dlq] == ["doomed"]


def test_graph_levels_and_cycle():
    g = TaskGraph()
    g.add_task("arch", agent="a", title="arch")
    g.add_task("db", agent="b", title="db", deps=["arch"])
    g.add_task("api", agent="c", title="api", deps=["arch"])
    assert g.levels() == [["arch"], ["db", "api"]]
    assert DependencyResolver(g).ready(["arch"]) == ["db", "api"]
    assert DependencyResolver(g).ready([]) == ["arch"]

    bad = TaskGraph()
    bad.add_task("x", deps=["y"])
    bad.add_task("y", deps=["x"])
    with pytest.raises(ValueError):
        bad.levels()
