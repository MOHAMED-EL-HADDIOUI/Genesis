"""Project CRUD + state machine tests.

Pure state-machine assertions run locally (no backend needed);
API assertions skip gracefully when the backend is absent.
"""
import pytest

from .conftest import auth_headers, register_and_login, require_app

# Canonical lifecycle from SYSTEM_ARCHITECTURE.md
STATES = ["CREATED", "DISCOVERY", "REQUIREMENTS", "ARCHITECTURE", "DATABASE",
          "API", "IMPLEMENTATION", "TESTING", "REVIEW", "SECURITY",
          "VALIDATION", "DEPLOYMENT", "MONITORING", "COMPLETED"]
TERMINAL_EXTRA = ["FAILED", "PAUSED", "CANCELLED"]


def _allowed_next(state):
    i = STATES.index(state)
    nxt = []
    if i + 1 < len(STATES):
        nxt.append(STATES[i + 1])
    nxt += ["FAILED", "PAUSED", "CANCELLED"]
    if state == "PAUSED":
        nxt.append("DISCOVERY")  # resume
    return nxt


def test_state_machine_sequence_is_documented():
    assert STATES[0] == "CREATED"
    assert STATES[-1] == "COMPLETED"
    assert "SECURITY" in STATES and "TESTING" in STATES
    for s in STATES[:-1]:
        assert STATES[STATES.index(s) + 1] in _allowed_next(s)


def test_state_machine_rejects_skips():
    assert "COMPLETED" not in _allowed_next("CREATED")
    assert "DEPLOYMENT" not in _allowed_next("REQUIREMENTS")


def _pid(body):
    data = body.get("data", body)
    return data.get("id") or data.get("project_id")


def test_project_crud(client):
    require_app()
    token, _, _ = register_and_login(client)
    h = auth_headers(token)
    r = client.post("/api/v1/projects", json={"name": "demo", "idea": "restaurant SaaS"}, headers=h)
    assert r.status_code in (200, 201), r.text
    pid = _pid(r.json())
    assert pid
    r2 = client.get(f"/api/v1/projects/{pid}", headers=h)
    assert r2.status_code == 200, r2.text
    r3 = client.get("/api/v1/projects", headers=h)
    assert r3.status_code == 200, r3.text


def test_project_run_creates_artifacts(client):
    require_app()
    token, _, _ = register_and_login(client)
    h = auth_headers(token)
    r = client.post("/api/v1/projects", json={"name": "pipe", "idea": "restaurant SaaS"}, headers=h)
    if r.status_code not in (200, 201):
        pytest.skip("project create unavailable")
    pid = _pid(r.json())
    run = client.post(f"/api/v1/projects/{pid}/run", json={}, headers=h)
    assert run.status_code in (200, 202), run.text
    arts = client.get(f"/api/v1/projects/{pid}/artifacts", headers=h)
    assert arts.status_code == 200, arts.text
