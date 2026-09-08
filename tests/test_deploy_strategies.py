"""Blue/green + canary + rolling strategies: health-gated promotion, auto-rollback."""
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from tests.conftest import auth_headers, register_and_login


def _make_project(client, token, name="strat-proj"):
    r = client.post("/api/v1/projects", json={"name": name},
                    headers=auth_headers(token))
    assert r.status_code == 201, f"project create failed: {r.status_code} {r.text}"
    return r.json()["id"]


class _Handler(BaseHTTPRequestHandler):
    code = 200

    def do_GET(self):
        self.send_response(type(self).code)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *args):
        pass


def _serve(code):
    handler = type("H", (_Handler,), {"code": code})
    srv = HTTPServer(("127.0.0.1", 0), handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, f"http://127.0.0.1:{srv.server_port}/healthz"


def _advance(client, token, pid, dep):
    return client.post(f"/api/v1/projects/{pid}/deployments/{dep}/advance",
                       headers=auth_headers(token))


def test_canary_full_lifecycle(client):
    token, _, _ = register_and_login(client)
    pid = _make_project(client, token)
    srv, url = _serve(200)
    try:
        r = client.post(f"/api/v1/projects/{pid}/deployments/advanced",
                        json={"strategy": "canary", "version": "v1",
                              "health_url": url},
                        headers=auth_headers(token))
        assert r.status_code == 201, r.text
        body = r.json()
        assert body["traffic_pct"] == 10
        assert body["status"] == "running"
        dep = body["id"]

        r = _advance(client, token, pid, dep)
        assert r.status_code == 200, r.text
        assert r.json()["traffic_pct"] == 50
        assert r.json()["status"] == "running"

        r = _advance(client, token, pid, dep)
        assert r.json()["traffic_pct"] == 100

        r = _advance(client, token, pid, dep)
        assert r.json()["status"] == "healthy"
        assert r.json()["traffic_pct"] == 100

        # terminal -> 409
        r = _advance(client, token, pid, dep)
        assert r.status_code == 409, r.text
    finally:
        srv.shutdown()


def test_failing_health_auto_rollback(client):
    token, _, _ = register_and_login(client)
    pid = _make_project(client, token)
    srv, url = _serve(500)
    try:
        r = client.post(f"/api/v1/projects/{pid}/deployments/advanced",
                        json={"strategy": "canary", "health_url": url},
                        headers=auth_headers(token))
        dep = r.json()["id"]
        r = _advance(client, token, pid, dep)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body.get("rolled_back") is True
        assert body["status"] == "rolled_back"
        # already terminal -> 409
        r = _advance(client, token, pid, dep)
        assert r.status_code == 409
    finally:
        srv.shutdown()


def test_blue_green_switch_supersedes_old_live(client):
    token, _, _ = register_and_login(client)
    pid = _make_project(client, token)
    srv, url = _serve(200)
    try:
        # first deployment becomes healthy (rolling, no health_url -> pass)
        r = client.post(f"/api/v1/projects/{pid}/deployments/advanced",
                        json={"strategy": "rolling", "version": "v1",
                              "environment": "production"},
                        headers=auth_headers(token))
        old = r.json()["id"]
        r = _advance(client, token, pid, old)
        assert r.json()["status"] == "healthy"

        r = client.post(f"/api/v1/projects/{pid}/deployments/advanced",
                        json={"strategy": "blue-green", "version": "v2",
                              "environment": "production", "health_url": url},
                        headers=auth_headers(token))
        assert r.status_code == 201, r.text
        assert r.json()["traffic_pct"] == 0
        assert r.json()["promoted_from"] == old
        new = r.json()["id"]

        r = _advance(client, token, pid, new)
        body = r.json()
        assert body["status"] == "healthy"
        assert body["traffic_pct"] == 100

        from genesis_api import db as dbmod
        with dbmod.get_db() as conn:
            row = conn.execute("SELECT status FROM deployments WHERE id = ?",
                               (old,)).fetchone()
        assert row["status"] == "superseded"
    finally:
        srv.shutdown()


def test_rolling_healthy_immediately(client):
    token, _, _ = register_and_login(client)
    pid = _make_project(client, token)
    r = client.post(f"/api/v1/projects/{pid}/deployments/advanced",
                    json={"strategy": "rolling", "version": "v9"},
                    headers=auth_headers(token))
    assert r.json()["traffic_pct"] == 100
    dep = r.json()["id"]
    r = _advance(client, token, pid, dep)
    assert r.json()["status"] == "healthy"


def test_rollback_endpoint(client):
    token, _, _ = register_and_login(client)
    pid = _make_project(client, token)
    r = client.post(f"/api/v1/projects/{pid}/deployments/advanced",
                    json={"strategy": "rolling"},
                    headers=auth_headers(token))
    dep = r.json()["id"]
    r = client.post(f"/api/v1/projects/{pid}/deployments/{dep}/rollback",
                    json={}, headers=auth_headers(token))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "rolled_back"
    r = client.post(f"/api/v1/projects/{pid}/deployments/{dep}/rollback",
                    json={}, headers=auth_headers(token))
    assert r.status_code == 409


def test_rollback_healthy_allowed(client):
    token, _, _ = register_and_login(client)
    pid = _make_project(client, token)
    r = client.post(f"/api/v1/projects/{pid}/deployments/advanced",
                    json={"strategy": "rolling"},
                    headers=auth_headers(token))
    dep = r.json()["id"]
    assert _advance(client, token, pid, dep).json()["status"] == "healthy"
    r = client.post(f"/api/v1/projects/{pid}/deployments/{dep}/rollback",
                    json={}, headers=auth_headers(token))
    assert r.status_code == 200
    assert r.json()["status"] == "rolled_back"


def test_invalid_strategy_422(client):
    token, _, _ = register_and_login(client)
    pid = _make_project(client, token)
    r = client.post(f"/api/v1/projects/{pid}/deployments/advanced",
                    json={"strategy": "big-bang"},
                    headers=auth_headers(token))
    assert r.status_code == 422, r.text


def test_unknown_deployment_404(client):
    token, _, _ = register_and_login(client)
    pid = _make_project(client, token)
    r = _advance(client, token, pid, "nope")
    assert r.status_code == 404


def test_cross_tenant_forbidden(client):
    token_a, _, _ = register_and_login(client)
    token_b, _, _ = register_and_login(client)
    pid = _make_project(client, token_a)
    r = client.post(f"/api/v1/projects/{pid}/deployments/advanced",
                    json={"strategy": "rolling"},
                    headers=auth_headers(token_b))
    assert r.status_code in (403, 404), r.text


def test_unauthenticated_401(client):
    r = client.post("/api/v1/projects/x/deployments/advanced",
                    json={"strategy": "rolling"})
    assert r.status_code == 401, r.text
    r = client.post("/api/v1/projects/x/deployments/y/advance")
    assert r.status_code == 401, r.text
