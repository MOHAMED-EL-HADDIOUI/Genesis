"""Repo intelligence: risk hotspots rank complex untested code; search finds it."""
from tests.conftest import auth_headers, register_and_login

COMPLEX_SRC = "\n".join(
    [f"def branch_{i}(x):" for i in range(12)]
    + ["    if x:\n        return 1\n    return 0\n"] * 1
    + ["result = 0\nfor i in range(100):\n    if i % 2:\n        result += i\n"]
) + "x = 'pad'\n" * 400

SIMPLE_SRC = "def add(a, b):\n    return a + b\n"
SIMPLE_TEST = "from app import add\n\ndef test_add():\n    assert add(1, 2) == 3\n"


def _seed(client, headers, pid):
    client.post(f"/api/v1/projects/{pid}/files",
                json={"path": "risky.py", "content": COMPLEX_SRC}, headers=headers)
    client.post(f"/api/v1/projects/{pid}/files",
                json={"path": "app.py", "content": SIMPLE_SRC}, headers=headers)
    client.post(f"/api/v1/projects/{pid}/files",
                json={"path": "test_app.py", "content": SIMPLE_TEST}, headers=headers)


def test_risk_ranks_complex_uncovered_first(client):
    token, _, _ = register_and_login(client)
    h = auth_headers(token)
    p = client.post("/api/v1/projects", json={"name": "Risky", "idea": "x"}, headers=h)
    pid = p.json()["id"]
    _seed(client, h, pid)

    r = client.get(f"/api/v1/projects/{pid}/risk", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["hotspots"], body
    # risky.py: 12+ branches, no tests → must outrank covered app.py
    assert body["hotspots"][0]["path"] == "risky.py"
    assert body["hotspots"][0]["factors"]["has_tests"] is False
    app_entry = next(x for x in body["hotspots"] if x["path"] == "app.py")
    assert app_entry["factors"]["has_tests"] is True
    assert app_entry["score"] < body["hotspots"][0]["score"]


def test_search_answers_where_is_it(client):
    token, _, _ = register_and_login(client)
    h = auth_headers(token)
    p = client.post("/api/v1/projects", json={"name": "Search", "idea": "x"}, headers=h)
    pid = p.json()["id"]
    _seed(client, h, pid)

    r = client.get(f"/api/v1/projects/{pid}/search", params={"q": "branch_7"}, headers=h)
    assert r.status_code == 200, r.text
    results = r.json()["results"]
    assert results and results[0]["path"] == "risky.py"
    assert "branch_7" in results[0]["snippet"]

    bad = client.get(f"/api/v1/projects/{pid}/search", params={"q": "  "}, headers=h)
    assert bad.status_code == 422

    anon = client.get(f"/api/v1/projects/{pid}/risk")
    assert anon.status_code in (401, 403)
