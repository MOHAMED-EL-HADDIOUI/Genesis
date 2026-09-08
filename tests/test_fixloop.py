"""FixLoop repair + workspace/repair API tests."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
API_SRC = ROOT / "apps" / "api"
for p in (str(ROOT), str(API_SRC)):
    if p not in sys.path:
        sys.path.insert(0, p)

import pytest  # noqa: E402

from packages.workspace import fixloop as fixmod  # noqa: E402
from packages.workspace import manager as mgrmod  # noqa: E402
from tests.conftest import auth_headers, register_and_login, require_app  # noqa: E402

PY = sys.executable

CART_OK = "def total(prices):\n    s = 0\n    for p in prices:\n        s += p\n    return s\n"
CART_BUG = "def total(prices):\n    s = 0\n    for p in prices:\n        s += p\n    return s + 1\n"
CART_TEST = ("from app import total\n\n\ndef test_total():\n"
             "    assert total([1, 2, 3]) == 6\n\n\ndef test_total_empty():\n"
             "    assert total([]) == 0\n")

FAIL_CMD = [PY, "-m", "pytest", "-q"]


def _mgr(tmp_path):
    return mgrmod.WorkspaceManager(tmp_path / "ws")


def test_fixloop_inject_fail_repair_pass(tmp_path):
    mgr = _mgr(tmp_path)
    mgr.create("p1", "greenfield")
    mgr.write_file("p1", "app.py", CART_OK)
    mgr.write_file("p1", "test_app.py", CART_TEST)
    ok = mgr.run("p1", FAIL_CMD, timeout=120)
    assert ok["returncode"] == 0

    # inject bug -> fail
    mgr.write_file("p1", "app.py", CART_BUG)
    bad = mgr.run("p1", FAIL_CMD, timeout=120)
    assert bad["returncode"] != 0

    res = fixmod.FixLoop(max_attempts=3, timeout_s=30).repair(
        mgr, FAIL_CMD, {"project_id": "p1", "phase": "test"})
    assert res["fixed"] is True
    assert res["attempts"] >= 1
    assert res["evidence"]["stderr"]
    assert res["evidence"]["patch"] or res["evidence"]["patches"]

    final = mgr.run("p1", FAIL_CMD, timeout=120)
    assert final["returncode"] == 0, final["stdout"][-2000:] + final["stderr"][-2000:]


def test_fixloop_blocked_when_no_strategy(tmp_path):
    mgr = _mgr(tmp_path)
    mgr.create("p1", "greenfield")
    mgr.write_file("p1", "app.py", "def f():\n    return 1\n")
    mgr.write_file("p1", "test_app.py", "from app import f\n\n\ndef test_f():\n    assert f() == 2\n")
    res = fixmod.FixLoop(max_attempts=2, timeout_s=30).repair(
        mgr, FAIL_CMD, {"project_id": "p1", "phase": "test"})
    assert res["fixed"] is False
    assert res["status"] == "BLOCKED"
    assert res["attempts"] >= 1
    assert res["diagnosis"]


def _pid(body):
    data = body.get("data", body)
    return data.get("id") or data.get("project_id")


def test_api_workspace_crud_and_run(client):
    require_app()
    token, _, _ = register_and_login(client)
    h = auth_headers(token)
    p = client.post("/api/v1/projects", json={"name": "ws demo", "idea": "workspace CRUD"}, headers=h)
    assert p.status_code in (200, 201), p.text
    pid = _pid(p.json())

    c = client.post(f"/api/v1/projects/{pid}/workspace", json={"source": "greenfield"}, headers=h)
    assert c.status_code == 201, c.text
    assert "app.py" in c.json()["files"]

    lst = client.get(f"/api/v1/projects/{pid}/workspace", headers=h)
    assert lst.status_code == 200, lst.text
    assert any(f["path"] == "app.py" for f in lst.json()["files"])

    run = client.post(f"/api/v1/projects/{pid}/workspace/run",
                      json={"cmd": [PY, "-m", "pytest", "-q"]}, headers=h)
    assert run.status_code == 200, run.text
    assert run.json()["returncode"] == 0


def test_api_repair_buggy_project_returns_fixed(client):
    require_app()
    token, _, _ = register_and_login(client)
    h = auth_headers(token)
    p = client.post("/api/v1/projects", json={"name": "buggy", "idea": "repair me"}, headers=h)
    assert p.status_code in (200, 201), p.text
    pid = _pid(p.json())

    c = client.post(f"/api/v1/projects/{pid}/workspace",
                    json={"source": "fixture:buggy-project"}, headers=h)
    assert c.status_code == 201, c.text

    imp = client.get(f"/api/v1/projects/{pid}/impact", params={"path": "app.py"}, headers=h)
    assert imp.status_code == 200, imp.text
    assert "affected_tests" in imp.json()

    rep = client.post(f"/api/v1/projects/{pid}/repair",
                      json={"failing_cmd": [PY, "-m", "pytest", "-q"]}, headers=h)
    assert rep.status_code == 200, rep.text
    body = rep.json()
    assert body["fixed"] is True
    assert body["evidence"]["stderr"]
    assert body["attempts"] >= 1


def test_api_intel2_endpoints(client):
    require_app()
    token, _, _ = register_and_login(client)
    h = auth_headers(token)
    p = client.post("/api/v1/projects", json={"name": "mono", "idea": "intel me"}, headers=h)
    assert p.status_code in (200, 201), p.text
    pid = _pid(p.json())
    c = client.post(f"/api/v1/projects/{pid}/workspace",
                    json={"source": "fixture:monorepo"}, headers=h)
    assert c.status_code == 201, c.text

    s = client.get(f"/api/v1/projects/{pid}/intel2/symbols", params={"name": "process"}, headers=h)
    assert s.status_code == 200, s.text
    assert s.json()["symbol"]["file"] == "pkg_a/core.py"

    callers = client.get(f"/api/v1/projects/{pid}/intel2/callers",
                         params={"name": "process"}, headers=h)
    assert callers.status_code == 200, callers.text
    assert any(x.startswith("pkg_b/service.py") for x in callers.json()["callers"])

    br = client.get(f"/api/v1/projects/{pid}/intel2/breaks",
                    params={"path": "pkg_a/core.py"}, headers=h)
    assert br.status_code == 200, br.text
    assert "pkg_b/test_service.py" in br.json()["affected_tests"]
