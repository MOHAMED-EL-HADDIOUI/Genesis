"""CLI tests against an in-process stub HTTP server (fully offline)."""
import json
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "apps" / "cli" / "genesis.py"

PROJECT = {"id": "abc", "name": "Demo", "state": "draft", "status": "draft"}
OPENAPI = {"openapi": "3.0.0",
           "paths": {"/api/v1/projects": {},
                     "/api/v1/projects/{id}": {},
                     "/api/v1/projects/{id}/deployments": {},
                     "/api/v1/projects/{id}/export": {}}}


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
        if path == "/api/v1/projects/abc":
            self._send(200, PROJECT)
        elif path == "/api/v1/projects/bad":
            self._send(500, {"error": {"code": "boom", "message": "stub failure"}})
        elif path == "/api/v1/health":
            self._send(200, {"status": "ok", "version": "0.3.0"})
        elif path == "/api/v1/ready":
            self._send(200, {"ready": True, "db": "ok", "version": "0.3.0"})
        elif path == "/openapi.json":
            self._send(200, OPENAPI)
        elif path == "/api/v1/org/redaction-check":
            self._send(200, {"pattern_count": 4, "patterns": ["a", "b", "c", "d"]})
        else:
            self._send(404, {"error": {"code": "not_found", "message": "nope"}})

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        if length:
            self.rfile.read(length)
        path = self.path.split("?", 1)[0]
        if path == "/api/v1/projects":
            self._send(201, PROJECT)
        elif path == "/api/v1/projects/abc/run":
            self._send(200, {**PROJECT, "state": "in_progress"})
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


def test_cli_status_json(api_url):
    r = _cli("--api-url", api_url, "--json", "status", "abc")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["id"] == "abc"


def test_cli_project_create_and_run(api_url):
    r = _cli("--api-url", api_url, "--json", "project-create", "Demo", "--idea", "x")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["id"] == "abc"
    r = _cli("--api-url", api_url, "--json", "run", "abc")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["state"] == "in_progress"


def test_cli_validate_all_pass(api_url):
    r = _cli("--api-url", api_url, "validate")
    assert r.returncode == 0, r.stderr + r.stdout
    assert r.stdout.count("PASS") == 3


def test_cli_verify_all_pass(api_url):
    r = _cli("--api-url", api_url, "verify-all")
    assert r.returncode == 0, r.stderr + r.stdout
    for area in ("Architecture", "Database", "API", "Frontend", "Backend",
                 "Workflow", "Agents", "Sandbox", "Git", "Testing",
                 "Security", "Policies", "Deployments", "Observability"):
        assert f"PASS {area}" in r.stdout, f"missing PASS for {area}:\n{r.stdout}"
    assert "FAIL=0" in r.stdout


def test_cli_api_error_exit_2(api_url):
    r = _cli("--api-url", api_url, "--json", "status", "bad")
    assert r.returncode == 2
    assert "error" in r.stderr.lower()


def test_cli_usage_exit_2(api_url):
    r = _cli("--api-url", api_url, "project-create")  # missing NAME
    assert r.returncode == 2


def test_cli_init_writes_config(tmp_path):
    r = _cli("--api-url", "http://localhost:9000", "init", cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    cfg = json.loads((tmp_path / ".genesis" / "config.json").read_text(encoding="utf-8"))
    assert cfg == {"api_url": "http://localhost:9000"}
