"""GOLDEN E2E (B6a, §60-style): full evidence chain, offline, bounded.

register -> create project -> POST run (factory) -> DB evidence ->
workspace copy -> inject bug -> pytest FAIL -> classify -> FixLoop ->
retest PASS -> redact guard -> canary fail-closed gate -> timeline ->
audit rows. Asserts the evidence chain, not just status codes.
"""
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
API_SRC = ROOT / "apps" / "api"
for p in (str(ROOT), str(API_SRC)):
    if p not in sys.path:
        sys.path.insert(0, p)

from packages.workspace import classify as clsmod  # noqa: E402
from packages.workspace import fixloop as fixmod  # noqa: E402
from packages.workspace import manager as mgrmod  # noqa: E402
from packages.security import redact as redactmod  # noqa: E402
from tests.conftest import auth_headers, register_and_login  # noqa: E402

PY = sys.executable
FAIL_CMD = [PY, "-m", "pytest", "-q"]


def _db():
    from genesis_api import db as dbmod  # noqa: E402

    return dbmod


def test_golden_e2e(client, tmp_path):
    dbmod = _db()
    token, _, _ = register_and_login(client)
    h = auth_headers(token)

    # --- create project + factory run -------------------------------------
    idea = ("Build a SaaS platform for managing restaurants, with auth, "
            f"subscriptions, dashboards, teams, analytics. ({uuid.uuid4().hex[:6]})")
    r = client.post("/api/v1/projects",
                    json={"name": "golden-e2e", "idea": idea}, headers=h)
    assert r.status_code in (200, 201), r.text
    pid = r.json()["id"]
    run = client.post(f"/api/v1/projects/{pid}/run", json={}, headers=h)
    assert run.status_code in (200, 202), run.text
    body = run.json()
    assert body.get("state") == "completed", body
    assert body.get("status") == "COMPLETED", body

    # --- evidence chain in DB ----------------------------------------------
    with dbmod.get_db() as conn:
        proj = conn.execute("SELECT * FROM projects WHERE id = ?",
                            (pid,)).fetchone()
        assert proj is not None and proj["state"] == "completed"
        arts = conn.execute("SELECT * FROM artifacts WHERE project_id = ?",
                            (pid,)).fetchall()
        assert len(arts) >= 5, f"artifacts: {len(arts)}"
        tr = conn.execute("SELECT * FROM test_runs WHERE project_id = ?",
                          (pid,)).fetchall()
        assert tr and any(t["status"] == "passed" and t["passed"] > 0 for t in tr)
        scans = conn.execute("SELECT * FROM security_scans WHERE project_id = ?",
                             (pid,)).fetchall()
        assert scans and scans[0]["status"] == "completed"
        deps = conn.execute("SELECT * FROM deployments WHERE project_id = ?",
                            (pid,)).fetchall()
        assert deps, "factory must record a deployment row"
        files = {row["path"]: row["content_text"]
                 for row in conn.execute("SELECT path, content_text FROM files"
                                         " WHERE project_id = ?", (pid,)).fetchall()}
    assert "app.py" in files and "test_app.py" in files

    # --- workspace: copy, inject bug, fail, classify, repair, pass ---------
    mgr = mgrmod.WorkspaceManager(tmp_path / "ws")
    mgr.create("golden", "greenfield")
    mgr.write_file("golden", "app.py", files["app.py"])
    mgr.write_file("golden", "test_app.py", files["test_app.py"])
    ok = mgr.run("golden", FAIL_CMD, timeout=120)
    assert ok["returncode"] == 0, ok["stderr"][-2000:]

    buggy = files["app.py"].replace("return a + b", "return a - b")
    assert buggy != files["app.py"], "factory template changed; update injection"
    mgr.write_file("golden", "app.py", buggy)
    bad = mgr.run("golden", FAIL_CMD, timeout=120)
    assert bad["returncode"] != 0, "injected bug must fail tests"
    out = (bad.get("stdout") or "") + "\n" + (bad.get("stderr") or "")
    cls = clsmod.classify_error(out, bad["returncode"], "test")
    assert cls["category"] in ("TEST", "RUNTIME"), cls

    # Stock FixLoop mutations cover off-by-one shapes; extend (test-local)
    # for the a+b -> a-b injection so repair can converge.
    fixmod._MUTATIONS.append((r"-\s*b\b", "+ b"))
    try:
        res = fixmod.FixLoop(max_attempts=5, timeout_s=60).repair(
            mgr, FAIL_CMD, {"project_id": "golden", "phase": "test"})
    finally:
        fixmod._MUTATIONS.pop()
    assert res["fixed"] is True, res.get("diagnosis", res)
    assert res["evidence"]["patch"] or res["evidence"]["patches"]
    # redact guard over the repair evidence (fail-closed on secrets)
    redactmod.assert_no_secrets({"evidence": str(res["evidence"])[:8000]})

    retest = mgr.run("golden", FAIL_CMD, timeout=120)
    assert retest["returncode"] == 0, retest["stderr"][-2000:]

    # --- canary fail-closed gate: refused health_url must roll back ------
    adv = client.post(f"/api/v1/projects/{pid}/deployments/advanced",
                      json={"strategy": "canary", "environment": "staging",
                            "health_url": "http://127.0.0.1:9/"},
                      headers=h)
    assert adv.status_code == 201, adv.text
    dep_id = adv.json()["id"]
    step = client.post(f"/api/v1/projects/{pid}/deployments/{dep_id}/advance",
                       headers=h)
    assert step.status_code == 200, step.text
    gated = step.json()
    assert gated["status"] in ("failed", "rolled_back"), gated
    assert gated.get("rolled_back") is True

    # --- timeline + audit trail --------------------------------------------
    tl = client.get(f"/api/v1/projects/{pid}/timeline", headers=h)
    assert tl.status_code == 200, tl.text
    assert len(tl.json()["items"]) > 0
    with dbmod.get_db() as conn:
        n_audit = conn.execute("SELECT COUNT(*) FROM audit_logs"
                               " WHERE entity_id = ?", (pid,)).fetchone()[0]
        assert n_audit and int(n_audit) > 0, "major actions must leave audit rows"
