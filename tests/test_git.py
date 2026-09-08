"""Git integration endpoints: traceable AI modifications per project."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
API_SRC = ROOT / "apps" / "api"
if str(API_SRC) not in sys.path:
    sys.path.insert(0, str(API_SRC))

import pytest  # noqa: E402

from tests.conftest import auth_headers, register_and_login  # noqa: E402


def test_git_commit_diff_log_flow(client):
    from genesis_api.main import app  # noqa

    assert app is not None
    token, _, _ = register_and_login(client)
    h = auth_headers(token)
    p = client.post("/api/v1/projects", json={"name": "Git Shop", "idea": "git traced shop"}, headers=h)
    assert p.status_code == 201, p.text
    pid = p.json()["id"]

    c = client.post(f"/api/v1/projects/{pid}/git/commit",
                    json={"message": "checkpoint 1", "agent": "backend-agent"}, headers=h)
    assert c.status_code == 201, c.text
    body = c.json()
    assert body["ok"] is True
    assert body["agent"] == "backend-agent"

    d = client.get(f"/api/v1/projects/{pid}/git/diff", headers=h)
    assert d.status_code == 200, d.text
    assert d.json()["project_id"] == pid

    lg = client.get(f"/api/v1/projects/{pid}/git/log", headers=h)
    assert lg.status_code == 200, lg.text
    assert "commits" in lg.json()


def test_git_requires_auth(client):
    r = client.get("/api/v1/projects/whatever/git/log")
    assert r.status_code in (401, 403, 404)


def test_git_cross_tenant_blocked(client):
    token_a, _, _ = register_and_login(client)
    token_b, _, _ = register_and_login(client)
    pa = client.post("/api/v1/projects", json={"name": "A", "idea": "x"},
                     headers=auth_headers(token_a))
    pid = pa.json()["id"]
    r = client.get(f"/api/v1/projects/{pid}/git/log", headers=auth_headers(token_b))
    assert r.status_code in (403, 404)
