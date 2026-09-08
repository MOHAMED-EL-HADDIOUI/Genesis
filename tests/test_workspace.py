"""Workspace manager + sandbox2 + patch + classify + impact + intel2 tests."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from packages.workspace import classify as clsmod  # noqa: E402
from packages.workspace import impact as impactmod  # noqa: E402
from packages.workspace import intel2 as intelmod  # noqa: E402
from packages.workspace import manager as mgrmod  # noqa: E402
from packages.workspace import patch as patchmod  # noqa: E402
from packages.workspace import sandbox2 as sbx  # noqa: E402

PY = sys.executable
FIXTURES = ROOT / "fixtures"


@pytest.fixture()
def mgr(tmp_path):
    return mgrmod.WorkspaceManager(tmp_path / "ws")


def test_create_write_read_list_run_diff_rollback_destroy(mgr):
    r = mgr.create("p1", "greenfield")
    assert r["project_id"] == "p1"
    assert set(mgrmod.SUBDIRS) <= set(r["dirs"])
    assert "app.py" in r["files"] and "test_app.py" in r["files"]

    mgr.write_file("p1", "app.py", "def add(a, b):\n    return a + b\n")
    assert "return a + b" in mgr.read("p1", "app.py")
    names = {f["path"] for f in mgr.list("p1")}
    assert "app.py" in names and "test_app.py" in names

    run = mgr.run("p1", [PY, "-c", "print('hi')"], timeout=30)
    assert run["returncode"] == 0 and "hi" in run["stdout"] and not run["timed_out"]

    mgr.write_file("p1", "app.py", "def add(a, b):\n    return a - b\n")
    d = mgr.diff("p1")
    assert "app.py" in d["files_changed"] and "return a - b" in d["diff"]

    rb = mgr.rollback("p1")
    assert rb["ok"] is True
    assert "return a + b" in mgr.read("p1", "app.py")
    assert mgr.diff("p1")["files_changed"] == []

    assert mgr.destroy("p1")["ok"] is True
    assert not mgr.path("p1").exists()


def test_run_greenfield_pytest_passes(mgr):
    mgr.create("p1", "greenfield")
    res = mgr.run("p1", [PY, "-m", "pytest", "-q"], timeout=120)
    assert res["returncode"] == 0, res["stdout"][-2000:] + res["stderr"][-2000:]


def test_sandbox_timeout_kills_process_group(tmp_path):
    res = sbx.run([PY, "-c", "import time; time.sleep(30)"], cwd=str(tmp_path),
                  timeout_s=2)
    assert res["timed_out"] is True
    assert res["returncode"] == 124


def test_sandbox_output_cap(tmp_path):
    res = sbx.run([PY, "-c", "print('x' * 200000)"], cwd=str(tmp_path),
                  timeout_s=30, max_output_kb=64)
    assert res["returncode"] == 0
    assert res["truncated"] is True
    assert len(res["stdout"].encode("utf-8")) <= 65 * 1024


def test_sandbox_cwd_jail(tmp_path):
    res = sbx.run([PY, "-c", "print(1)"], cwd=str(tmp_path), timeout_s=10,
                  jail=str(tmp_path / "elsewhere"))
    assert res["returncode"] != 0 and "jail" in res["stderr"]


def test_patch_roundtrip_and_size_guard(mgr):
    mgr.create("p1", "greenfield")
    before = mgr.read("p1", "app.py")
    after = "def add(a, b):\n    return a + b + 0\n"
    p = patchmod.make_patch(before, after, "app.py")
    assert p["before_hash"] != p["after_hash"] and "app.py" in p["diff"]
    ap = patchmod.apply_patch(mgr, p["diff"], agent="backend-agent",
                              task="t", reason="test", project_id="p1")
    assert ap["ok"] is True
    assert "+ 0" in mgr.read("p1", "app.py")

    big = "".join(f"+line {i}\n" for i in range(600))
    big_diff = ("--- a/big.txt\n+++ b/big.txt\n@@ -0,0 +1 @@\n" + big)
    guard = patchmod.apply_patch(mgr, big_diff, project_id="p1")
    assert guard["ok"] is False and guard.get("approval_required") is True


@pytest.mark.parametrize("stderr,category,agent", [
    ("SyntaxError: invalid syntax (app.py, line 3)", "SYNTAX", "backend-agent"),
    ("ModuleNotFoundError: No module named 'httpx'", "DEPENDENCY", "backend-agent"),
    ("FAILED test_app.py::test_total - AssertionError: assert 7 == 6", "TEST", "testing-agent"),
    ("sqlite3.OperationalError: no such table: customers", "DATABASE", "database-agent"),
    ("found hardcoded secret in config", "SECURITY", "security-agent"),
    ("readiness probe failed: health check failed", "DEPLOYMENT", "deployment-agent"),
    ("401 Unauthorized: invalid credentials", "AUTHENTICATION", "security-agent"),
    ("ConnectionRefusedError: [Errno 111] connection refused", "NETWORK", "deployment-agent"),
])
def test_classifier_routes(stderr, category, agent):
    out = clsmod.classify_error(stderr, 1, "test")
    assert out["category"] == category
    assert out["agent"] == agent


def test_classifier_frontend_override():
    out = clsmod.classify_error("TypeError: Cannot read properties of null (App.jsx:12)", 1, "build")
    assert out["category"] == "TYPE"
    assert out["agent"] == "frontend-agent"


def test_classifier_evidence_bundle():
    ev = clsmod.build_evidence(["pytest", "-q"], "FAILED x", 1, "test",
                               files=["a.py"], patch="diff", validation={"ok": True})
    assert ev["category"] == "TEST" and ev["route_agent"] == "testing-agent"
    assert ev["files"] == ["a.py"] and ev["validation"] == {"ok": True}


def test_impact_monorepo_contains_importing_test():
    ana = impactmod.TestImpactAnalyzer(FIXTURES / "monorepo")
    res = ana.analyze("pkg_a/core.py")
    assert "pkg_b/test_service.py" in res["affected_tests"]
    assert "pkg_b/test_service.py" in res["minimal"]
    assert any(s["name"] == "process" for s in res["affected_symbols"])
    full = ana.full_regression()
    assert "test_app.py" in full and "pkg_b/test_service.py" in full


def test_intel2_callers_and_breaks_on_monorepo():
    root = FIXTURES / "monorepo"
    sym = intelmod.where_implemented(root, "process")
    assert sym is not None and sym["file"] == "pkg_a/core.py" and sym["kind"] == "function"
    callers = intelmod.callers_of(root, "process")
    assert any(c.startswith("pkg_b/service.py") for c in callers)
    breaks = intelmod.what_breaks(root, "pkg_a/core.py")
    assert "pkg_b/test_service.py" in breaks["affected_tests"]
    idx = intelmod.index_workspace(root)
    assert idx["imports"]["pkg_b/service.py"]
    assert idx["tests_map"]["pkg_a/core.py"]


def test_vulnerable_fixture_is_detectable():
    try:
        from packages.security import scanner as sec
    except ImportError:
        from security import scanner as sec  # type: ignore
    findings = sec.scan_source(str(FIXTURES / "vulnerable-project"))
    cats = {f["category"] for f in findings}
    assert "hardcoded_secret" in cats
    assert "sqli" in cats
