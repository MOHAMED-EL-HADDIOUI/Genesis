"""Project export endpoints: zip bundle + manifest (fully offline)."""
import hashlib
import io
import shutil
import zipfile
from pathlib import Path

from tests.conftest import auth_headers, register_and_login, require_app


def _seed_project_dir(pid: str) -> Path:
    d = Path.cwd() / "generated_projects" / pid
    d.mkdir(parents=True, exist_ok=True)
    (d / "app.py").write_text("print('hello genesis')\n", encoding="utf-8")
    (d / "schema.sql").write_text("CREATE TABLE t(id TEXT);\n", encoding="utf-8")
    return d


def _make_project(client):
    require_app()
    token, _, _ = register_and_login(client)
    h = auth_headers(token)
    r = client.post("/api/v1/projects", json={"name": "Export Me", "idea": "x"}, headers=h)
    assert r.status_code == 201, r.text
    return token, h, r.json()["id"]


def test_export_zip_and_manifest(client):
    token, h, pid = _make_project(client)
    d = _seed_project_dir(pid)
    try:
        z = client.get(f"/api/v1/projects/{pid}/export?format=zip", headers=h)
        assert z.status_code == 200, z.text
        assert "application/zip" in z.headers["content-type"]
        names = zipfile.ZipFile(io.BytesIO(z.content)).namelist()
        assert "app.py" in names
        assert "schema.sql" in names
        assert "docs/README.md" in names
        assert "docs/ARCHITECTURE.md" in names
        assert "docs/API.md" in names

        m = client.get(f"/api/v1/projects/{pid}/export/manifest", headers=h)
        assert m.status_code == 200, m.text
        body = m.json()
        assert body["project_id"] == pid
        assert body["count"] == len(names) == len(body["files"])
        assert {f["path"] for f in body["files"]} == set(names)
        app_entry = next(f for f in body["files"] if f["path"] == "app.py")
        app_bytes = (d / "app.py").read_bytes()
        assert app_entry["sha256"] == hashlib.sha256(app_bytes).hexdigest()
        assert app_entry["size"] == len(app_bytes)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_export_missing_dir_404(client):
    _, h, pid = _make_project(client)
    r = client.get(f"/api/v1/projects/{pid}/export?format=zip", headers=h)
    assert r.status_code == 404
    m = client.get(f"/api/v1/projects/{pid}/export/manifest", headers=h)
    assert m.status_code == 404


def test_export_requires_auth(client):
    _, _, pid = _make_project(client)
    assert client.get(f"/api/v1/projects/{pid}/export").status_code in (401, 403)
    assert client.get(f"/api/v1/projects/{pid}/export/manifest").status_code in (401, 403)


def test_export_bad_format_422(client):
    _, h, pid = _make_project(client)
    d = _seed_project_dir(pid)
    try:
        r = client.get(f"/api/v1/projects/{pid}/export?format=tar", headers=h)
        assert r.status_code == 422
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_export_cross_tenant_blocked(client):
    _, h_a, pid = _make_project(client)
    token_b, _, _ = register_and_login(client)
    r = client.get(f"/api/v1/projects/{pid}/export?format=zip",
                   headers=auth_headers(token_b))
    assert r.status_code in (403, 404)
