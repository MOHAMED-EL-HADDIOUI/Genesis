"""Multi-repo + git hosting + webhooks + review bot (v0.4 workstream C5).

Tenant-scoped endpoints over the ``repositories`` / ``repo_links`` /
``review_comments`` / ``webhooks`` tables (migration 004). Mutating calls
write audit rows. Vendor HTTP is dry-run shaped by default: webhooks verify
HMAC when a secret is configured, reviews persist without network, and
issue-to-PR never auto-merges (``requires_policy`` gate).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status

from genesis_api import db as dbmod
from genesis_api.security import assert_org_access, get_current_user, resolve_org_id

try:
    from packages.repos import (  # type: ignore
        graphset as _graphset,
        hosting as _hosting,
        reviewbot as _reviewbot,
        triage as _triage,
        webhooks as _webhooks,
    )
except ImportError:  # `<root>/packages` itself on sys.path (see main.py)
    from repos import (  # type: ignore
        graphset as _graphset,
        hosting as _hosting,
        reviewbot as _reviewbot,
        triage as _triage,
        webhooks as _webhooks,
    )

router = APIRouter(prefix="/api/v1", tags=["repos"])

_REPO_PROVIDERS = ("local", "github", "gitlab", "bitbucket")
_MAX_DIFF_BYTES = 200_000


def _audit(conn, org_id: str, actor: str, action: str, entity_id: str,
           meta: dict[str, Any] | None = None) -> None:
    conn.execute(
        "INSERT INTO audit_logs(id, org_id, actor_id, action, entity, entity_id,"
        " meta_json, request_id, created_at) VALUES (?, ?, ?, ?, 'repository', ?, ?, '', ?)",
        (dbmod.gen_id(), org_id, actor, action, entity_id,
         json.dumps(meta or {}, separators=(",", ":")), dbmod.now_iso()),
    )


def _actor(user: dict) -> str:
    return str(user.get("id") or user.get("sub") or "user")


def _repo_row(conn, repo_id: str, user: dict) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM repositories WHERE id = ?",
                       (str(repo_id),)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "not_found",
                                                     "message": "Repository not found"})
    repo = dbmod.row_to_dict(row)
    assert_org_access(user, str(repo["org_id"]))
    return repo


def _generated_candidates(project_id: str) -> list[Path]:
    here = Path.cwd()
    return [
        here / "generated_projects" / project_id,
        here.parent / "generated_projects" / project_id,
        Path(__file__).resolve().parents[3] / "generated_projects" / project_id,
        here / "apps" / "api" / "generated_projects" / project_id,
    ]


def _generated_dir(project_id: str) -> Path | None:
    for c in _generated_candidates(str(project_id)):
        if c.is_dir():
            return c
    return None


def _ref_from_remote(provider: str, remote_url: str) -> str:
    """Best-effort ``owner/repo`` (or group/project) ref from a remote URL."""
    raw = str(remote_url or "").strip()
    if not raw:
        return ""
    if provider == "local":
        return raw
    if "@" in raw and ":" in raw:  # git@host:owner/repo.git
        raw = raw.rsplit(":", 1)[-1]
    elif "://" in raw:  # https://host/owner/repo.git
        raw = raw.split("://", 1)[-1].split("/", 1)[-1] if "/" in raw.split("://", 1)[-1] else ""
    if raw.endswith(".git"):
        raw = raw[:-4]
    parts = [p for p in raw.strip("/").split("/") if p]
    if len(parts) >= 2:
        return "/".join(parts[-2:])
    return "/".join(parts)


# ---------------------------------------------------------------------------
# Repositories CRUD
# ---------------------------------------------------------------------------

@router.post("/repos", status_code=status.HTTP_201_CREATED)
def repos_create(payload: dict = Body(default_factory=dict),
                 user: dict = Depends(get_current_user)):
    provider = str(payload.get("provider") or "local").strip().lower()
    if provider not in _REPO_PROVIDERS:
        raise HTTPException(status_code=422, detail={"code": "bad_provider",
            "message": f"provider must be one of {list(_REPO_PROVIDERS)}"})
    remote_url = str(payload.get("remote_url") or "").strip()[:500]
    if not remote_url:
        raise HTTPException(status_code=422, detail={"code": "remote_required",
            "message": "Body {remote_url} is required"})
    default_branch = str(payload.get("default_branch") or "main").strip()[:80] or "main"
    project_id = str(payload.get("project_id") or "")[:80]
    with dbmod.get_db() as conn:
        org_id = resolve_org_id(user, payload.get("org_id"))
        if project_id:
            prow = conn.execute("SELECT * FROM projects WHERE id = ?",
                                (project_id,)).fetchone()
            if prow is None:
                raise HTTPException(status_code=404, detail={"code": "not_found",
                    "message": "Project not found"})
            assert_org_access(user, str(dbmod.row_to_dict(prow)["org_id"]))
        rid = dbmod.gen_id()
        conn.execute(
            "INSERT INTO repositories(id, org_id, project_id, provider, remote_url,"
            " default_branch, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (rid, org_id, project_id, provider, remote_url,
             default_branch, dbmod.now_iso()),
        )
        _audit(conn, org_id, _actor(user), "repos.create", rid,
               {"provider": provider, "remote_url": remote_url})
    return {"id": rid, "org_id": org_id, "project_id": project_id,
            "provider": provider, "remote_url": remote_url,
            "default_branch": default_branch}


@router.get("/repos")
def repos_list(org_id: str | None = Query(default=None),
               user: dict = Depends(get_current_user)):
    with dbmod.get_db() as conn:
        oid = resolve_org_id(user, org_id)
        rows = conn.execute(
            "SELECT * FROM repositories WHERE org_id = ? ORDER BY created_at DESC",
            (oid,)).fetchall()
    return {"org_id": oid, "repos": [dbmod.row_to_dict(r) for r in rows]}


@router.get("/repos/layout")
def repos_layout(project_id: str | None = Query(default=None),
                 user: dict = Depends(get_current_user)):
    """Detect monorepo|polyrepo|hybrid from a generated project dir (or repo root)."""
    if project_id:
        with dbmod.get_db() as conn:
            prow = conn.execute("SELECT * FROM projects WHERE id = ?",
                                (project_id,)).fetchone()
            if prow is None:
                raise HTTPException(status_code=404, detail={"code": "not_found",
                    "message": "Project not found"})
            assert_org_access(user, str(dbmod.row_to_dict(prow)["org_id"]))
        target = _generated_dir(project_id)
        if target is None:
            raise HTTPException(status_code=404, detail={"code": "no_workspace",
                "message": "No generated dir for this project yet"})
    else:
        target = Path.cwd()
    info = _graphset.describe_layout(target)
    return {"project_id": project_id or "", "root": info["root"],
            "layout": info["layout"], "markers": info["markers"],
            "groups": info["groups"], "shared_imports": info["shared_imports"]}


@router.get("/repos/{repo_id}")
def repos_get(repo_id: str, user: dict = Depends(get_current_user)):
    with dbmod.get_db() as conn:
        repo = _repo_row(conn, repo_id, user)
    return repo


@router.patch("/repos/{repo_id}")
def repos_update(repo_id: str, payload: dict = Body(default_factory=dict),
                 user: dict = Depends(get_current_user)):
    allowed = {"remote_url", "default_branch", "provider", "project_id"}
    updates = {k: str(payload[k])[:500] for k in allowed if k in payload}
    if "provider" in updates and updates["provider"].lower() not in _REPO_PROVIDERS:
        raise HTTPException(status_code=422, detail={"code": "bad_provider",
            "message": f"provider must be one of {list(_REPO_PROVIDERS)}"})
    if not updates:
        raise HTTPException(status_code=422, detail={"code": "nothing_to_update",
            "message": "Provide one of remote_url/default_branch/provider/project_id"})
    with dbmod.get_db() as conn:
        repo = _repo_row(conn, repo_id, user)
        sets = ", ".join(f"{k} = ?" for k in updates)
        conn.execute(f"UPDATE repositories SET {sets} WHERE id = ?",
                     (*updates.values(), repo_id))
        _audit(conn, str(repo["org_id"]), _actor(user), "repos.update",
               repo_id, updates)
    return {"id": repo_id, **updates}


@router.delete("/repos/{repo_id}")
def repos_delete(repo_id: str, user: dict = Depends(get_current_user)):
    with dbmod.get_db() as conn:
        repo = _repo_row(conn, repo_id, user)
        conn.execute("DELETE FROM repositories WHERE id = ?", (repo_id,))
        _audit(conn, str(repo["org_id"]), _actor(user), "repos.delete", repo_id, {})
    return {"id": repo_id, "deleted": True}


# ---------------------------------------------------------------------------
# Links CRUD
# ---------------------------------------------------------------------------

@router.post("/repos/{repo_id}/links", status_code=status.HTTP_201_CREATED)
def links_create(repo_id: str, payload: dict = Body(default_factory=dict),
                 user: dict = Depends(get_current_user)):
    prefix = str(payload.get("path_prefix") or "").strip().strip("/")[:200]
    kind = str(payload.get("kind") or "service").strip()[:40] or "service"
    with dbmod.get_db() as conn:
        repo = _repo_row(conn, repo_id, user)
        lid = dbmod.gen_id()
        conn.execute(
            "INSERT INTO repo_links(id, org_id, project_id, repo_id, path_prefix,"
            " kind, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (lid, str(repo["org_id"]), str(repo.get("project_id", "")),
             repo_id, prefix, kind, dbmod.now_iso()),
        )
        _audit(conn, str(repo["org_id"]), _actor(user), "repos.links.create",
               lid, {"repo_id": repo_id, "path_prefix": prefix})
    return {"id": lid, "repo_id": repo_id, "path_prefix": prefix, "kind": kind}


@router.get("/repos/{repo_id}/links")
def links_list(repo_id: str, user: dict = Depends(get_current_user)):
    with dbmod.get_db() as conn:
        _repo_row(conn, repo_id, user)
        rows = conn.execute("SELECT * FROM repo_links WHERE repo_id = ?",
                            (repo_id,)).fetchall()
    return {"repo_id": repo_id, "links": [dbmod.row_to_dict(r) for r in rows]}


def _link_row(conn, link_id: str, user: dict) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM repo_links WHERE id = ?",
                       (str(link_id),)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "not_found",
                                                     "message": "Link not found"})
    link = dbmod.row_to_dict(row)
    assert_org_access(user, str(link["org_id"]))
    return link


@router.patch("/repos/links/{link_id}")
def links_update(link_id: str, payload: dict = Body(default_factory=dict),
                 user: dict = Depends(get_current_user)):
    allowed = {"path_prefix", "kind"}
    updates = {k: str(payload[k]).strip()[:200] for k in allowed if k in payload}
    if not updates:
        raise HTTPException(status_code=422, detail={"code": "nothing_to_update",
            "message": "Provide path_prefix and/or kind"})
    with dbmod.get_db() as conn:
        link = _link_row(conn, link_id, user)
        sets = ", ".join(f"{k} = ?" for k in updates)
        conn.execute(f"UPDATE repo_links SET {sets} WHERE id = ?",
                     (*updates.values(), link_id))
        _audit(conn, str(link["org_id"]), _actor(user), "repos.links.update",
               link_id, updates)
    return {"id": link_id, **updates}


@router.delete("/repos/links/{link_id}")
def links_delete(link_id: str, user: dict = Depends(get_current_user)):
    with dbmod.get_db() as conn:
        link = _link_row(conn, link_id, user)
        conn.execute("DELETE FROM repo_links WHERE id = ?", (link_id,))
        _audit(conn, str(link["org_id"]), _actor(user), "repos.links.delete",
               link_id, {})
    return {"id": link_id, "deleted": True}


# ---------------------------------------------------------------------------
# Webhooks incoming
# ---------------------------------------------------------------------------

def _webhook_secret(provider: str, payload: dict) -> str:
    if payload.get("secret"):
        return str(payload["secret"])
    env = os.environ.get(f"GENESIS_WEBHOOK_SECRET_{str(provider).upper()}", "")
    return env or os.environ.get("GENESIS_WEBHOOK_SECRET", "")


@router.post("/repos/webhooks/incoming", status_code=status.HTTP_201_CREATED)
def webhooks_incoming(payload: dict = Body(default_factory=dict),
                      user: dict = Depends(get_current_user)):
    provider = str(payload.get("provider") or "").strip().lower()
    if provider not in ("github", "gitlab", "bitbucket"):
        raise HTTPException(status_code=422, detail={"code": "bad_provider",
            "message": "provider must be github|gitlab|bitbucket"})
    headers = payload.get("headers") or {}
    body_payload = payload.get("payload")
    if not isinstance(body_payload, dict):
        raise HTTPException(status_code=422, detail={"code": "payload_required",
            "message": "Body {payload: {...}} is required"})
    if not isinstance(headers, dict):
        raise HTTPException(status_code=422, detail={"code": "bad_headers",
            "message": "Body {headers: {...}} must be an object"})
    secret = _webhook_secret(provider, payload)
    raw = payload.get("raw_body")
    verifiable = raw if isinstance(raw, str) else body_payload
    if secret:
        ok = _webhooks.verify_signature(provider, secret, verifiable, headers)
        if not ok:
            raise HTTPException(status_code=401, detail={"code": "invalid_signature",
                "message": "Webhook signature verification failed"})
        verified, unverified = True, False
    else:
        verified, unverified = False, True
    result = _webhooks.handle_event(provider, headers, body_payload,
                                    secret=secret or None)
    event = result["event"]
    delivery = str(headers.get("X-GitHub-Delivery", "")
                   or headers.get("x-github-delivery", "")
                   or headers.get("X-Gitlab-Event-UUID", "")
                   or headers.get("x-gitlab-event-uuid", "")
                   or headers.get("X-Request-UUID", ""))[:80]
    with dbmod.get_db() as conn:
        org_id = resolve_org_id(user, payload.get("org_id"))
        wid = dbmod.gen_id()
        conn.execute(
            "INSERT INTO webhooks(id, org_id, provider, repo_id, event, delivery_id,"
            " payload_json, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (wid, org_id, provider, str(event.get("repo", ""))[:200],
             str(event.get("type", "unknown"))[:40], delivery,
             json.dumps(body_payload, separators=(",", ":"))[:20000],
             "received", dbmod.now_iso()),
        )
        _audit(conn, org_id, _actor(user), "repos.webhook", wid,
               {"provider": provider, "event": event.get("type"),
                "verified": verified})
    return {"webhook_id": wid, "verified": verified,
            "unverified": unverified, "event": event, "job": result["job"],
            "findings": result["findings"]}


# ---------------------------------------------------------------------------
# Review bot
# ---------------------------------------------------------------------------

@router.post("/repos/review", status_code=status.HTTP_201_CREATED)
def repos_review(payload: dict = Body(default_factory=dict),
                 user: dict = Depends(get_current_user)):
    diff = str(payload.get("diff") or "")
    if not diff.strip():
        raise HTTPException(status_code=422, detail={"code": "diff_required",
            "message": "Body {diff} (unified diff text) is required"})
    if len(diff.encode("utf-8")) > _MAX_DIFF_BYTES:
        raise HTTPException(status_code=422, detail={"code": "diff_too_large",
            "message": f"Diff exceeds {_MAX_DIFF_BYTES} bytes"})
    files = payload.get("files") if isinstance(payload.get("files"), dict) else None
    pr_ref = str(payload.get("pr_ref") or "")[:120]
    repo_id = str(payload.get("repo_id") or "")
    with dbmod.get_db() as conn:
        if repo_id:
            repo = _repo_row(conn, repo_id, user)
            org_id = str(repo["org_id"])
            project_id = str(repo.get("project_id", ""))
        else:
            org_id = resolve_org_id(user, payload.get("org_id"))
            project_id = str(payload.get("project_id") or "")
        comments = _reviewbot.review_diff(diff, files)
        stored = 0
        for c in comments[:200]:
            conn.execute(
                "INSERT INTO review_comments(id, org_id, project_id, pr_ref, file,"
                " line, body, severity, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (dbmod.gen_id(), org_id, project_id, pr_ref,
                 str(c.get("file", ""))[:300], int(c.get("line", 0) or 0),
                 f"[{c.get('rule', '')}] {c.get('message', '')}"[:2000],
                 str(c.get("severity", "info"))[:20], dbmod.now_iso()),
            )
            stored += 1
        _audit(conn, org_id, _actor(user), "repos.review", repo_id or project_id,
               {"pr_ref": pr_ref, "comments": stored, "dry_run": True})
    return {"repo_id": repo_id, "pr_ref": pr_ref, "comments": comments,
            "count": len(comments), "persisted": stored, "dry_run": True}


# ---------------------------------------------------------------------------
# Issue triage + issue-to-PR
# ---------------------------------------------------------------------------

@router.post("/repos/issues/triage")
def issues_triage(payload: dict = Body(default_factory=dict),
                  user: dict = Depends(get_current_user)):
    title = str(payload.get("title") or "").strip()
    if not title:
        raise HTTPException(status_code=422, detail={"code": "title_required",
            "message": "Body {title} is required"})
    body = str(payload.get("body") or "")
    with dbmod.get_db() as conn:
        org_id = resolve_org_id(user, payload.get("org_id"))
        _audit(conn, org_id, _actor(user), "repos.triage", "",
               {"title": title[:120]})
    return {"org_id": org_id, **_triage.classify_issue(title, body)}


@router.post("/repos/issues/{issue_id}/to-pr", status_code=status.HTTP_201_CREATED)
def issue_to_pr(issue_id: str, payload: dict = Body(default_factory=dict),
                user: dict = Depends(get_current_user)):
    repo_id = str(payload.get("repo_id") or "").strip()
    if not repo_id:
        raise HTTPException(status_code=422, detail={"code": "repo_required",
            "message": "Body {repo_id} is required"})
    with dbmod.get_db() as conn:
        irow = conn.execute("SELECT * FROM issues WHERE id = ?",
                            (issue_id,)).fetchone()
        if irow is None:
            raise HTTPException(status_code=404, detail={"code": "not_found",
                "message": "Issue not found"})
        issue = dbmod.row_to_dict(irow)
        assert_org_access(user, str(issue["org_id"]))
        repo = _repo_row(conn, repo_id, user)
        if str(repo["org_id"]) != str(issue["org_id"]):
            raise HTTPException(status_code=403, detail={"code": "forbidden",
                "message": "Repository and issue belong to different organizations"})

        triage = _triage.classify_issue(str(issue.get("title", "")),
                                        str(issue.get("body", "")))
        branch = f"genesis/issue-{str(issue_id)[:8]}-{triage['kind']}"
        base = str(repo.get("default_branch", "main") or "main")
        provider_name = str(repo.get("provider", "local") or "local").lower()
        remote_ref = _ref_from_remote(provider_name, str(repo.get("remote_url", "")))

        # Workspace branch change: descriptor + optional plan file in the
        # project's generated dir (created on demand, never reseeds).
        plan_file: str | None = None
        project_id = str(issue.get("project_id", "") or repo.get("project_id", ""))
        if project_id:
            gdir = _generated_dir(project_id)
            if gdir is None:
                cands = _generated_candidates(project_id)
                gdir = cands[0]
                gdir.mkdir(parents=True, exist_ok=True)
            try:
                plan_dir = gdir / ".genesis" / "branches" / branch.replace("/", "_")
                plan_dir.mkdir(parents=True, exist_ok=True)
                plan = {"branch": branch, "base": base, "issue_id": issue_id,
                        "title": str(issue.get("title", ""))[:200],
                        "triage": {k: triage[k] for k in
                                   ("kind", "priority", "severity", "recommended_agent")},
                        "created_at": dbmod.now_iso(),
                        "created_by": _actor(user)}
                (plan_dir / "plan.json").write_text(
                    json.dumps(plan, indent=2), encoding="utf-8")
                plan_file = str(plan_dir / "plan.json")
            except OSError:
                plan_file = None

        # PR descriptor via the provider's real request shape (dry-run: never sent).
        pr_shape: dict[str, Any] = {}
        pr_note = ""
        if provider_name == "local":
            pr_note = "local provider has no remote PR surface; descriptor only"
            pr_shape = {"method": "N/A", "url": str(repo.get("remote_url", "")),
                        "title": f"[{triage['kind']}] {issue.get('title', '')}"[:200],
                        "head": branch, "base": base}
        else:
            try:
                provider = _hosting.get_provider(provider_name)
                body = (f"Closes issue {issue_id}\n\nTriage: {triage['kind']} "
                        f"{triage['priority']} severity={triage['severity']}")
                pr_shape = provider.build_request(
                    "POST", provider.path("pr_create", ref=remote_ref or "unknown"),
                    {"title": f"[{triage['kind']}] {issue.get('title', '')}"[:200],
                     "head": branch, "base": base, "body": body})
                pr_note = "dry-run request shape; not sent (no tokens / no auto-merge)"
            except (ValueError, _hosting.ProviderError) as exc:
                pr_note = f"descriptor only: {exc}"
                pr_shape = {"head": branch, "base": base}

        policy_permit = payload.get("policy_permit") is True
        approved_by = str(payload.get("approved_by") or "").strip()
        requires_policy = not (policy_permit and approved_by)
        _audit(conn, str(issue["org_id"]), _actor(user), "repos.issue_to_pr",
               issue_id, {"repo_id": repo_id, "branch": branch,
                          "requires_policy": requires_policy})
    return {"issue_id": issue_id, "repo_id": repo_id, "branch": branch,
            "base": base, "plan_file": plan_file, "pr": pr_shape,
            "pr_note": pr_note, "triage": triage,
            "requires_policy": requires_policy, "merged": False,
            "policy": {"permit_required": True,
                       "hint": "set {policy_permit: true, approved_by: <user>} to clear"
                               " the gate; merge stays manual"}}
