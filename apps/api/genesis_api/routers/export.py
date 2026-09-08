"""Project export bundle: zip download + manifest.

Additive v0.3 workstream-B5 router — no existing route is modified.

- ``GET /api/v1/projects/{id}/export?format=zip`` — 200 application/zip
  of ``generated_projects/<id>/`` plus a generated ``docs/`` bundle
  (README / ARCHITECTURE / API derived from the project row).
- ``GET /api/v1/projects/{id}/export/manifest`` —
  ``{project_id, files: [{path, size, sha256}], count}``.

Tenant-scoped through the parent project row; downloads write audit rows.
"""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response

from genesis_api import db as dbmod
from genesis_api.security import assert_org_access, get_current_user

router = APIRouter(prefix="/api/v1/projects", tags=["export"])


# ---------------------------------------------------------------------------
# helpers (candidate resolution mirrors routers/git.py)
# ---------------------------------------------------------------------------

def _candidates(project_id: str) -> list[Path]:
    here = Path.cwd()
    return [
        here / "generated_projects" / project_id,
        here.parent / "generated_projects" / project_id,
        Path(__file__).resolve().parents[3] / "generated_projects" / project_id,
    ]


def _project_dir(project_id: str) -> Path | None:
    for cand in _candidates(project_id):
        if cand.is_dir():
            return cand
    return None


def _scoped_project(conn, project_id: str, user: dict) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404,
                            detail={"code": "not_found", "message": "Project not found"})
    project = dbmod.row_to_dict(row)
    assert_org_access(user, str(project["org_id"]))
    return project


def _audit(conn, org_id: str, actor_id: str, action: str,
           project_id: str, meta: dict[str, Any] | None = None) -> None:
    conn.execute(
        "INSERT INTO audit_logs(id, org_id, actor_id, action, entity, entity_id,"
        " meta_json, request_id, created_at) VALUES (?, ?, ?, ?, 'project', ?, ?, '', ?)",
        (dbmod.gen_id(), org_id, actor_id, action, project_id,
         json.dumps(meta or {}, separators=(",", ":"), default=str),
         dbmod.now_iso()),
    )


def _docs_bundle(project: dict[str, Any]) -> dict[str, str]:
    """Generated docs derived from the project row (bundled as docs/)."""
    pid = str(project.get("id") or "")
    name = str(project.get("name") or "Genesis project")
    desc = str(project.get("description") or "")
    state = str(project.get("state") or "draft")
    key = str(project.get("key") or "")
    readme = (
        f"# {name}\n\n{desc}\n\n"
        f"- project_id: `{pid}`\n- key: `{key}`\n- state: `{state}`\n"
        f"- org_id: `{project.get('org_id', '')}`\n"
    )
    arch = (
        f"# Architecture — {name}\n\n"
        f"Project `{pid}` (key `{key}`) is currently in state `{state}`.\n\n"
        "Generated factory layout:\n\n"
        "- `app.py` — application entrypoint\n"
        "- `schema.sql` — database schema\n"
        "- `openapi.yaml` — API contract\n"
        "- `Dockerfile` — container build\n"
        "- `test_app.py` — smoke tests\n"
    )
    api = (
        f"# API — {name}\n\n"
        "Core endpoint shapes for this project:\n\n"
        f"- `GET /api/v1/projects/{pid}` — project status\n"
        f"- `POST /api/v1/projects/{pid}/run` — run factory pipeline\n"
        f"- `GET /api/v1/projects/{pid}/workflow` — workflow tasks\n"
        f"- `GET /api/v1/projects/{pid}/agents` — agent runs\n"
        f"- `GET /api/v1/projects/{pid}/artifacts` — artifacts\n"
        f"- `GET /api/v1/projects/{pid}/tests` — test runs\n"
        f"- `GET /api/v1/projects/{pid}/security` — security scans\n"
        f"- `GET /api/v1/projects/{pid}/deployments` — deployments\n"
        f"- `GET /api/v1/projects/{pid}/export?format=zip` — this bundle\n"
    )
    return {"docs/README.md": readme,
            "docs/ARCHITECTURE.md": arch,
            "docs/API.md": api}


def _collect(project_id: str, project: dict[str, Any]) -> list[tuple[str, bytes]]:
    """Ordered (arcname, bytes) bundle: generated files + docs/."""
    d = _project_dir(project_id)
    if d is None:
        raise HTTPException(status_code=404,
                            detail={"code": "not_found",
                                    "message": "Project export not found"})
    entries: list[tuple[str, bytes]] = []
    for path in sorted(p for p in d.rglob("*") if p.is_file() and not p.is_symlink()):
        rel = path.relative_to(d).as_posix()
        if rel.startswith(".git/"):
            continue
        try:
            entries.append((rel, path.read_bytes()))
        except OSError:
            continue
    for arcname in sorted(_docs_bundle(project)):
        entries.append((arcname, _docs_bundle(project)[arcname].encode("utf-8")))
    entries.sort(key=lambda e: e[0])
    return entries


def _manifest_entries(entries: list[tuple[str, bytes]]) -> list[dict[str, Any]]:
    return [{"path": name, "size": len(blob),
             "sha256": hashlib.sha256(blob).hexdigest()}
            for name, blob in entries]


# ---------------------------------------------------------------------------
# endpoints
# ---------------------------------------------------------------------------

@router.get("/{id}/export/manifest")
def export_manifest(id: str, user: dict = Depends(get_current_user)):
    """Manifest of the export bundle (path/size/sha256 per file)."""
    with dbmod.get_db() as conn:
        project = _scoped_project(conn, id, user)
        entries = _collect(id, project)
        manifest = _manifest_entries(entries)
        _audit(conn, str(project["org_id"]), str(user["id"]),
               "export.manifest", id, {"count": len(manifest)})
    return {"project_id": id, "files": manifest, "count": len(manifest)}


@router.get("/{id}/export")
def export_zip(id: str,
               format: str = Query(default="zip"),
               user: dict = Depends(get_current_user)):
    """Download the project export bundle as a zip archive."""
    if format != "zip":
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail={"code": "bad_format",
                                    "message": "format must be 'zip'"})
    with dbmod.get_db() as conn:
        project = _scoped_project(conn, id, user)
        entries = _collect(id, project)
        manifest = _manifest_entries(entries)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for arcname, blob in entries:
                zf.writestr(arcname, blob)
        _audit(conn, str(project["org_id"]), str(user["id"]),
               "export.download", id,
               {"count": len(entries),
                "bytes": buf.tell(),
                "sha256": hashlib.sha256(buf.getvalue()).hexdigest()})
    return Response(content=buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition":
                             f'attachment; filename="{id}-export.zip"'})
