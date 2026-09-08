"""CLI v0.4 surface tests against an in-process stub HTTP server (offline).

Covers: runtime-status, sandbox-test, cloud plan/apply/destroy (SKIP-contract),
incident list/investigate, policy-check badges, eval scorecard, benchmark
(--skip-tests for speed), doctor four-state output, and the 16-area verify-all
with env matrix section.
"""
import json
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "apps" / "cli" / "genesis.py"

OPENAPI = {"openapi": "3.0.0",
           "paths": {"/api/v1/projects": {},
                     "/api/v1/projects/{id}": {},
                     "/api/v1/projects/{id}/deployments": {},
                     "/api/v1/projects/{id}/incidents": {},
                     "/api/v1/metrics": {}}}


class _Stub(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/api/v1/health":
            self._send(200, {"status": "ok", "version": "0.4.0"})
        elif path == "/api/v1/ready":
            self._send(200, {"ready": True, "db": "ok", "version": "0.4.0"})
        elif path == "/openapi.json":
            self._send(200, OPENAPI)
        elif path == "/api/v1/org/redaction-check":
            self._send(200, {"pattern_count": 4, "patterns": ["a", "b", "c", "d"]})
        elif path == "/api/v1/metrics":
            self._send(200, {"version": "0.4.0", "uptime_seconds": 42,
                             "tables": {"projects": 1}, "model_spend_usd": 0.0})
        elif path == "/api/v1/org/policies":
            self._send(200, {"org_id": "o", "items": [], "total": 0})
        elif path == "/api/v1/projects/p1/incidents":
            self._send(200, {"project_id": "p1",
                             "items": [{"id": "i1", "title": "bad deploy",
                                        "severity": "high", "status": "open"}]})
        elif path == "/api/v1/projects/p1/timeline":
            self._send(200, {"project_id": "p1", "items": []})
        elif path == "/api/v1/projects/p1/evals":
            self._send(200, {"items": [{"id": "e1", "score": 0.9, "passed": True},
                                       {"id": "e2", "score": 0.7, "passed": True}]})
        else:
            self._send(404, {"error": {"code": "not_found", "message": "nope"}})

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        if length:
            self.rfile.read(length)
        path = self.path.split("?", 1)[0]
        if path == "/api/v1/projects/p1/workspace/run":
            self._send(200, {"project_id": "p1", "returncode": 0,
                             "stdout": "ok", "stderr": "",
                             "timed_out": False})
        else:
            self._send(404, {"error": {"code": "not_found", "message": "nope"}})

    def log_message(self, *args):  # silence stderr noise
        pass


@pytest.fixture()
def api_url():
    server = HTTPServer(("127.0.0.1", 0), _Stub)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    thread.join(timeout=5)


def _cli(*args, cwd=ROOT):
    return subprocess.run([sys.executable, str(CLI), *args],
                          capture_output=True, text=True, cwd=str(cwd), timeout=60)


def test_runtime_status_up(api_url):
    r = _cli("--api-url", api_url, "--json", "runtime-status")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["runtime"] == "UP"


def test_sandbox_test_ok(api_url):
    r = _cli("--api-url", api_url, "--json", "sandbox-test", "p1",
             "--cmd", "python -c \"print(1)\"")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["returncode"] == 0


def test_cloud_plan_and_skip_contracts(api_url, tmp_path):
    arch = tmp_path / "arch.json"
    arch.write_text(json.dumps({"name": "web", "provider": "aws"}), encoding="utf-8")
    r = _cli("--api-url", api_url, "--json", "cloud-plan",
             "--arch-json", str(arch))
    assert r.returncode == 0, r.stderr
    body = json.loads(r.stdout)
    assert body["provider"] == "aws" and body["estimate_usd_month"] > 0
    for cmd in ("cloud-apply", "cloud-destroy"):
        r = _cli("--api-url", api_url, "--json", cmd, "--provider", "gcp")
        assert r.returncode == 0, r.stderr
        skipped = json.loads(r.stdout)
        assert skipped["status"] == "SKIPPED" and skipped["code"] == "SKIP"


def test_cloud_plan_bad_arch(api_url, tmp_path):
    r = _cli("--api-url", api_url, "cloud-plan",
             "--arch-json", str(tmp_path / "missing.json"))
    assert r.returncode == 2


def test_incident_list_and_investigate(api_url):
    r = _cli("--api-url", api_url, "--json", "incident", "list", "p1")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["items"][0]["id"] == "i1"
    r = _cli("--api-url", api_url, "--json", "incident", "investigate", "p1", "i1")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["incident"]["id"] == "i1"


def test_policy_check_badge(api_url):
    r = _cli("--api-url", api_url, "--json", "policy-check",
             "--action", "deploy", "--json-context", '{"production": true}')
    assert r.returncode == 0, r.stderr
    body = json.loads(r.stdout)
    assert body["badge"] in ("SAFE", "REQUIRES APPROVAL", "BLOCKED")


def test_eval_scorecard(api_url):
    r = _cli("--api-url", api_url, "--json", "eval", "p1")
    assert r.returncode == 0, r.stderr
    body = json.loads(r.stdout)
    assert body["source"] == "api" and body["evals"] == 2
    assert body["mean_score"] == pytest.approx(0.8)


def test_benchmark_skip_tests(api_url):
    r = _cli("--api-url", api_url, "benchmark", "--skip-tests")
    assert r.returncode == 0, r.stderr + r.stdout
    assert "workflow (12-task DAG)" in r.stdout


def test_doctor_four_state(api_url):
    r = _cli("--api-url", api_url, "doctor")
    assert r.returncode in (0, 1), r.stderr
    for state in ("PASS", "SKIPPED"):
        assert state in r.stdout
    for check in ("database", "queue", "docker", "git", "llm", "oauth",
                  "cloud", "filesystem", "sandbox", "network",
                  "migrations", "config"):
        assert check in r.stdout, f"missing doctor check {check}:\n{r.stdout}"


def test_verify_all_16_areas_plus_matrix(api_url):
    r = _cli("--api-url", api_url, "verify-all")
    assert r.returncode == 0, r.stderr + r.stdout
    for area in ("Architecture", "Database", "API", "Frontend", "Backend",
                 "Workflow", "Agents", "Sandbox", "Git", "Testing",
                 "Security", "Policies", "Deployments", "Observability",
                 "Docker", "Cloud", "Incident", "Recovery"):
        assert area in r.stdout, f"missing area {area}:\n{r.stdout}"
    for env in ("LOCAL", "CI", "DOCKER", "CLOUD"):
        assert env in r.stdout, f"missing env row {env}:\n{r.stdout}"
    assert "FAIL=0" in r.stdout
