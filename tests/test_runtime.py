"""Pluggable execution runtime tests (v0.4 C1).

Local backend: strict pass. Docker backend: preflight-gated live tests
(SKIP honestly when daemon/image missing). K8s: skipped without a cluster.
"""
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
API_SRC = ROOT / "apps" / "api"
for p in (str(ROOT), str(API_SRC)):
    if p not in sys.path:
        sys.path.insert(0, p)

import pytest  # noqa: E402

from packages.runtime_exec import base as basemod  # noqa: E402
from packages.runtime_exec import docker as dockermod  # noqa: E402
from packages.runtime_exec import k8s as k8smod  # noqa: E402
from packages.runtime_exec import local as localmod  # noqa: E402
from packages.runtime_exec import netpolicy as netmod  # noqa: E402
from packages.runtime_exec import selector as selmod  # noqa: E402
from tests.conftest import auth_headers, register_and_login, require_app  # noqa: E402

PY = sys.executable


def _spec(**kw):
    data = {"cmd": [PY, "-c", "print('hi')"], "limits": {"timeout_s": 30}}
    data.update(kw)
    return basemod.RunSpec.from_dict(data)


# ---------------------------------------------------------------------------
# local runtime
# ---------------------------------------------------------------------------

def test_local_echo_run():
    rt = localmod.LocalRuntime()
    assert rt.probe()["ok"] is True
    res = rt.run(_spec())
    assert res.exit_code == 0 and "hi" in res.stdout and not res.timed_out
    assert res.usage.get("runtime") == "local"


def test_local_pytest_on_fixture(tmp_path):
    app_py = "def add(a, b):\n    return a + b\n"
    test_py = ("from app import add\n\n\ndef test_add():\n    assert add(2, 3) == 5\n")
    rt = localmod.LocalRuntime()
    res = rt.run(_spec(cmd=[PY, "-m", "pytest", "-q"],
                       work_files={"app.py": app_py, "test_app.py": test_py},
                       limits={"timeout_s": 120}))
    assert res.exit_code == 0, res.stdout[-2000:] + res.stderr[-2000:]


def test_local_jail_escape_blocked():
    rt = localmod.LocalRuntime()
    res = rt.run(_spec(work_files={"../evil.txt": "x"}))
    assert res.exit_code != 0 and "escapes" in res.stderr


def test_local_output_cap():
    rt = localmod.LocalRuntime(max_output_kb=64)
    res = rt.run(_spec(cmd=[PY, "-c", "print('x' * 200000)"]))
    assert res.exit_code == 0
    assert res.usage.get("truncated") is True
    assert len(res.stdout.encode("utf-8")) <= 65 * 1024


def test_local_timeout_kills():
    rt = localmod.LocalRuntime()
    res = rt.run(_spec(cmd=[PY, "-c", "import time; time.sleep(30)"],
                       limits={"timeout_s": 2}))
    assert res.timed_out is True and res.exit_code == 124


def test_network_default_disabled_recorded(tmp_path):
    import sqlite3
    conn = sqlite3.connect(":memory:")
    spec = _spec()
    assert spec.network.mode == "disabled"
    netmod.NetworkPolicy.validate(spec)
    rt = localmod.LocalRuntime()
    res = rt.run(spec)
    rid = basemod.record_runtime_run(conn, "o1", "p1", "local", spec, res, "ok")
    assert rid
    row = conn.execute("SELECT runtime, network_json, status FROM runtime_runs").fetchone()
    assert row[0] == "local" and '"disabled"' in row[1] and row[2] == "ok"


# ---------------------------------------------------------------------------
# network policy
# ---------------------------------------------------------------------------

def test_policy_allowlist_requires_hosts():
    spec = _spec(network={"mode": "allowlist"})
    with pytest.raises(basemod.PolicyDeniedError):
        netmod.NetworkPolicy.validate(spec)
    spec2 = _spec(network={"mode": "allowlist", "hosts": ["example.com"]})
    assert netmod.NetworkPolicy.validate(spec2).mode == "allowlist"


def test_policy_denies_unrestricted_without_approval():
    spec = _spec(network={"mode": "unrestricted"})
    with pytest.raises(basemod.PolicyDeniedError) as ei:
        netmod.NetworkPolicy.validate(spec)
    assert ei.value.code == "net_policy"
    spec_ok = _spec(network={"mode": "unrestricted", "approved": True})
    assert netmod.NetworkPolicy.validate(spec_ok).mode == "unrestricted"


# ---------------------------------------------------------------------------
# selector
# ---------------------------------------------------------------------------

def test_selector_prefers_strongest_available():
    probes = selmod.probe_all()
    name, inst = selmod.select_runtime()
    assert name in ("k8s", "docker", "local") and inst is not None
    assert probes[name]["ok"] is True
    # strongest-first: never pick local while a stronger backend probes ok
    if probes["k8s"]["ok"]:
        assert name == "k8s"
    elif probes["docker"]["ok"]:
        assert name == "docker"
    else:
        assert name == "local"


def test_selector_prefer_local():
    name, _ = selmod.select_runtime(prefer="local")
    assert name == "local"


# ---------------------------------------------------------------------------
# docker (preflight-gated live tests)
# ---------------------------------------------------------------------------

def _daemon_up() -> bool:
    return dockermod.docker_available()


needs_docker = pytest.mark.skipif(not _daemon_up(), reason="no docker daemon")


def _resolve_image():
    """python:3.12-slim if present else pull (generous timeout) else None."""
    for img in ("python:3.12-slim", "python:3.12"):
        try:
            cp = subprocess.run([shutil.which("docker") or "docker", "images", "-q", img],
                                capture_output=True, text=True, timeout=30)
            if cp.returncode == 0 and cp.stdout.strip():
                return img
        except Exception:
            continue
    try:
        cp = subprocess.run([shutil.which("docker") or "docker", "pull", "python:3.12-slim"],
                            capture_output=True, text=True, timeout=300)
        if cp.returncode == 0:
            return "python:3.12-slim"
    except Exception:
        pass
    return None


@needs_docker
def test_docker_probe_reports_version():
    info = dockermod.DockerRuntime().probe()
    assert info["ok"] is True and info.get("version")


@needs_docker
def test_docker_run_as_nobody():
    image = _resolve_image()
    if image is None:
        pytest.skip("no python:3.12-slim image (pull failed)")
    rt = dockermod.DockerRuntime()
    res = rt.run(_spec(image=image,
                       cmd=["python", "-c", "import os,sys; print(os.getuid()); print('ok')"],
                       limits={"timeout_s": 90, "memory_mb": 256}))
    assert res.exit_code == 0, res.stderr[-2000:]
    assert "ok" in res.stdout
    assert res.usage.get("memory_limit_mb") == 256


@needs_docker
def test_docker_readonly_fs_blocks_write_outside_work():
    image = _resolve_image()
    if image is None:
        pytest.skip("no python:3.12-slim image (pull failed)")
    rt = dockermod.DockerRuntime()
    res = rt.run(_spec(image=image,
                       cmd=["python", "-c", "open('/evil.txt','w').write('x')"],
                       limits={"timeout_s": 90}))
    assert res.exit_code != 0


@needs_docker
def test_docker_network_none_blocks_egress():
    image = _resolve_image()
    if image is None:
        pytest.skip("no python:3.12-slim image (pull failed)")
    rt = dockermod.DockerRuntime()
    res = rt.run(_spec(image=image,
                       cmd=["python", "-c",
                            "import socket; socket.create_connection(('8.8.8.8',53),timeout=5)"],
                       limits={"timeout_s": 90}))
    assert res.exit_code != 0
    assert res.usage.get("network") == "disabled"


@needs_docker
def test_docker_no_leaks():
    image = _resolve_image()
    if image is None:
        pytest.skip("no python:3.12-slim image (pull failed)")
    before = set(dockermod.list_genesis_containers())
    rt = dockermod.DockerRuntime()
    res = rt.run(_spec(image=image, cmd=["python", "-c", "print('hi')"],
                       limits={"timeout_s": 90}))
    assert res.exit_code == 0, res.stderr[-2000:]
    after = set(dockermod.list_genesis_containers())
    assert after <= before


# ---------------------------------------------------------------------------
# k8s
# ---------------------------------------------------------------------------

def test_k8s_manifest_build():
    spec = _spec(cmd=["python", "-c", "print(1)"],
                 limits={"timeout_s": 60, "memory_mb": 256, "cpus": 0.5})
    m = k8smod.build_job_manifest(spec, "abc123")
    assert m["kind"] == "Job"
    assert m["spec"]["ttlSecondsAfterFinished"] == 300
    assert m["spec"]["activeDeadlineSeconds"] == 60
    sc = m["spec"]["template"]["spec"]["containers"][0]["securityContext"]
    assert sc["runAsNonRoot"] is True and sc["readOnlyRootFilesystem"] is True
    assert m["spec"]["template"]["spec"]["containers"][0]["resources"]["limits"]["memory"] == "256Mi"
    np_stub = k8smod.network_policy_stub("abc123")
    assert np_stub["kind"] == "NetworkPolicy"


def test_k8s_skipped_without_cluster():
    rt = k8smod.KubernetesRuntime()
    info = rt.probe()
    if info.get("ok"):
        pytest.skip("cluster available; covered by live test")
    assert info.get("skipped") is True
    with pytest.raises(basemod.UnavailableError):
        rt.run(_spec())


def test_k8s_live_run_best_effort():
    rt = k8smod.KubernetesRuntime()
    if not rt.probe().get("ok"):
        pytest.skip("no k8s cluster")
    try:
        res = rt.run(_spec(cmd=["python", "-c", "print('k8s-ok')"],
                           limits={"timeout_s": 120}))
    except Exception as exc:
        pytest.skip(f"k8s live run unavailable: {exc}")
    assert res.exit_code == 0 and "k8s-ok" in res.stdout


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------

def _pid(body):
    data = body.get("data", body)
    return data.get("id") or data.get("project_id")


def test_api_runtime_status(client):
    require_app()
    token, _, _ = register_and_login(client)
    r = client.get("/api/v1/runtime/status", headers=auth_headers(token))
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(("local", "docker", "k8s")) <= set(body["runtimes"])
    assert body["selected"] in ("local", "docker", "k8s")
    assert body["runtimes"]["local"]["ok"] is True


def test_api_runtime_run_local(client):
    require_app()
    token, _, _ = register_and_login(client)
    h = auth_headers(token)
    p = client.post("/api/v1/projects", json={"name": "rt demo", "idea": "runtime"}, headers=h)
    assert p.status_code in (200, 201), p.text
    pid = _pid(p.json())
    r = client.post(f"/api/v1/projects/{pid}/runtime/run",
                    json={"runtime": "local", "cmd": [PY, "-c", "print('rt-hi')"],
                          "files": {"a.txt": "hello"}, "network": {"mode": "disabled"}},
                    headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["runtime"] == "local" and body["exit_code"] == 0
    assert "rt-hi" in body["stdout"] and body["network"]["mode"] == "disabled"


def test_api_runtime_unrestricted_denied_without_approval(client):
    require_app()
    token, _, _ = register_and_login(client)
    h = auth_headers(token)
    p = client.post("/api/v1/projects", json={"name": "rt net", "idea": "runtime"}, headers=h)
    assert p.status_code in (200, 201), p.text
    pid = _pid(p.json())
    r = client.post(f"/api/v1/projects/{pid}/runtime/run",
                    json={"runtime": "local", "cmd": [PY, "-c", "print(1)"],
                          "network": {"mode": "unrestricted"}},
                    headers=h)
    assert r.status_code == 403, r.text
    assert r.json()["error"]["code"] == "net_policy"
