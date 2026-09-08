"""Git hosting providers: GitHub, GitLab, Bitbucket Cloud (stdlib ``urllib`` only).

Every provider exposes one common interface covering repos / branches /
commits / PRs / reviews / checks / issues / webhooks / releases / tags,
with real request builders and response parsers matching each vendor's
documented REST shapes:

- GitHub: ``https://api.github.com`` + ``Accept: application/vnd.github+json``
- GitLab: ``<base>/api/v4`` + ``PRIVATE-TOKEN`` header, URL-encoded project ref
- Bitbucket Cloud: ``https://api.bitbucket.org/2.0`` + ``Bearer`` token

No network call is ever made without a token: auth-requiring methods raise
:exc:`UnavailableError` first (``credential_probe`` states this explicitly).
``build_request`` returns the exact ``{method, url, headers, body}`` shape
without sending, so dry-runs and stub-server tests exercise real shapes
with zero vendor access.
"""

from __future__ import annotations

import abc
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


class UnavailableError(RuntimeError):
    """Raised when a live vendor call needs a token that is not configured."""


class ProviderError(RuntimeError):
    """Raised for vendor HTTP failures or unsupported operations."""

    def __init__(self, message: str, status: int | None = None,
                 body: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.body = str(body or "")[:1000]


def _qs(params: dict[str, Any]) -> str:
    clean = {k: v for k, v in params.items() if v is not None and v != ""}
    return ("?" + urllib.parse.urlencode(clean)) if clean else ""


class HostingProvider(abc.ABC):
    """Common interface all vendors implement."""

    name = "base"
    default_base = ""
    token_env = ""

    # Endpoint path templates; ``{ref}`` is the repo ref (already encoded).
    PATHS: dict[str, str] = {"probe": "/user"}

    def __init__(self, token: str | None = None, base_url: str | None = None,
                 timeout_s: int = 15) -> None:
        env_tok = os.environ.get(self.token_env, "") if self.token_env else ""
        self.token = str(token if token is not None else env_tok or "").strip()
        self.base_url = str(base_url or self.default_base).rstrip("/")
        self.timeout_s = max(1, int(timeout_s))

    # -- plumbing ------------------------------------------------------
    def require_token(self) -> str:
        if not self.token:
            raise UnavailableError(
                f"{self.name}: no token configured "
                f"(pass token= or set {self.token_env}); live calls skipped")
        return self.token

    def encode_ref(self, ref: str) -> str:
        return str(ref).strip().strip("/")

    def auth_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.require_token()}"}

    def path(self, kind: str, **kw: Any) -> str:
        try:
            tmpl = self.PATHS[kind]
        except KeyError:
            raise ProviderError(f"{self.name} has no endpoint {kind!r}")
        if "ref" in kw and kw["ref"] is not None:
            kw["ref"] = self.encode_ref(str(kw["ref"]))
        return tmpl.format(**kw)

    def build_request(self, method: str, path: str,
                      body: dict[str, Any] | None = None,
                      params: dict[str, Any] | None = None) -> dict[str, Any]:
        """Return the exact HTTP shape without sending (dry-run friendly)."""
        headers = dict(self.default_headers())
        if self.token:
            headers.update(self.auth_headers())
        return {"method": str(method).upper(),
                "url": self.base_url + path + _qs(params or {}),
                "headers": headers,
                "body": body}

    def default_headers(self) -> dict[str, str]:
        return {"Accept": "application/json", "User-Agent": "genesis-repos/0.4"}

    def send(self, method: str, path: str,
             body: dict[str, Any] | None = None,
             params: dict[str, Any] | None = None) -> Any:
        """Send one JSON request; returns the decoded payload."""
        self.require_token()
        shape = self.build_request(method, path, body, params)
        data = None
        headers = dict(shape["headers"])
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(shape["url"], data=data, headers=headers,
                                     method=shape["method"])
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return json.loads(raw) if raw.strip() else {}
        except urllib.error.HTTPError as exc:
            try:
                detail = exc.read().decode("utf-8", errors="replace")
            except Exception:
                detail = ""
            raise ProviderError(
                f"{self.name} {shape['method']} {path} -> HTTP {exc.code}",
                status=exc.code, body=detail) from exc
        except OSError as exc:
            raise ProviderError(f"{self.name} request failed: {exc}") from exc

    def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        return self.send("GET", path, None, params)

    def _post(self, path: str, body: dict[str, Any] | None = None) -> Any:
        return self.send("POST", path, body)

    def _put(self, path: str, body: dict[str, Any] | None = None) -> Any:
        return self.send("PUT", path, body)

    def _delete(self, path: str) -> Any:
        return self.send("DELETE", path)

    @staticmethod
    def _items(payload: Any) -> list[Any]:
        if isinstance(payload, list):
            return payload
        if isinstance(payload, dict) and isinstance(payload.get("values"), list):
            return payload["values"]
        return []

    # -- probe ----------------------------------------------------------
    def credential_probe(self) -> dict[str, Any]:
        """GET the vendor's identity endpoint. Raises UnavailableError w/o token."""
        self.require_token()
        try:
            data = self._get(self.path("probe"))
        except ProviderError as exc:
            return {"ok": False, "provider": self.name,
                    "error": str(exc)[:300], "status": exc.status}
        return {"ok": True, "provider": self.name, "user": self.parse_user(data)}

    # -- repos ----------------------------------------------------------
    def get_repo(self, ref: str) -> dict[str, Any]:
        return self.parse_repo(self._get(self.path("repo", ref=ref)))

    def list_repos(self, **params: Any) -> list[dict[str, Any]]:
        data = self._get(self.path("repos"), params or None)
        if isinstance(data, dict) and not isinstance(data.get("values"), list):
            data = [data]
        return [self.parse_repo(r) for r in self._items(data)]

    def create_repo(self, name: str, **kw: Any) -> dict[str, Any]:
        return self.parse_repo(
            self._post(self.path("repo_create"), self._repo_create_body(name, kw)))

    def _repo_create_body(self, name: str, kw: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    # -- branches -------------------------------------------------------
    def list_branches(self, ref: str, **params: Any) -> list[dict[str, Any]]:
        return [self.parse_branch(b) for b in
                self._items(self._get(self.path("branches", ref=ref), params or None))]

    def get_branch(self, ref: str, branch: str) -> dict[str, Any]:
        return self.parse_branch(
            self._get(self.path("branch", ref=ref, branch=branch)))

    def create_branch(self, ref: str, branch: str, from_ref: str) -> dict[str, Any]:
        raise NotImplementedError

    # -- commits ---------------------------------------------------------
    def list_commits(self, ref: str, **params: Any) -> list[dict[str, Any]]:
        return [self.parse_commit(c) for c in
                self._items(self._get(self.path("commits", ref=ref), params or None))]

    def get_commit(self, ref: str, sha: str) -> dict[str, Any]:
        return self.parse_commit(self._get(self.path("commit", ref=ref, sha=sha)))

    # -- pull requests ---------------------------------------------------
    def list_prs(self, ref: str, state: str = "open",
                 **params: Any) -> list[dict[str, Any]]:
        q = dict(params)
        q.setdefault(self._pr_state_param(), state)
        return [self.parse_pr(p) for p in
                self._items(self._get(self.path("prs", ref=ref), q))]

    def _pr_state_param(self) -> str:
        return "state"

    def get_pr(self, ref: str, number: str | int) -> dict[str, Any]:
        return self.parse_pr(self._get(self.path("pr", ref=ref, number=number)))

    def create_pr(self, ref: str, title: str, head: str, base: str,
                  body: str = "") -> dict[str, Any]:
        return self.parse_pr(self._post(
            self.path("pr_create", ref=ref),
            self._pr_create_body(title, head, base, body)))

    def _pr_create_body(self, title: str, head: str, base: str,
                        body: str) -> dict[str, Any]:
        raise NotImplementedError

    def merge_pr(self, ref: str, number: str | int, **kw: Any) -> dict[str, Any]:
        raise NotImplementedError

    # -- reviews ----------------------------------------------------------
    def list_reviews(self, ref: str, number: str | int) -> list[dict[str, Any]]:
        return [self.parse_review(r) for r in self._items(
            self._get(self.path("reviews", ref=ref, number=number)))]

    def create_review(self, ref: str, number: str | int, body: str,
                      event: str = "COMMENT",
                      comments: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        raise NotImplementedError

    # -- checks ------------------------------------------------------------
    def list_checks(self, ref: str, sha: str) -> list[dict[str, Any]]:
        return [self.parse_check(c) for c in self._items(
            self._get(self.path("checks", ref=ref, sha=sha)))]

    def get_check(self, ref: str, check_id: str | int,
                  sha: str = "") -> dict[str, Any]:
        return self.parse_check(
            self._get(self.path("check", ref=ref, check_id=check_id, sha=sha)))

    # -- issues -------------------------------------------------------------
    def list_issues(self, ref: str, state: str = "open",
                    **params: Any) -> list[dict[str, Any]]:
        q = dict(params)
        q.setdefault(self._issue_state_param(), state)
        return [self.parse_issue(i) for i in
                self._items(self._get(self.path("issues", ref=ref), q))]

    def _issue_state_param(self) -> str:
        return "state"

    def get_issue(self, ref: str, number: str | int) -> dict[str, Any]:
        return self.parse_issue(
            self._get(self.path("issue", ref=ref, number=number)))

    def create_issue(self, ref: str, title: str, body: str = "",
                     labels: list[str] | None = None) -> dict[str, Any]:
        return self.parse_issue(self._post(
            self.path("issue_create", ref=ref),
            self._issue_create_body(title, body, labels or [])))

    def _issue_create_body(self, title: str, body: str,
                           labels: list[str]) -> dict[str, Any]:
        return {"title": title, "body": body, "labels": labels}

    def comment_issue(self, ref: str, number: str | int,
                      body: str) -> dict[str, Any]:
        return self.parse_issue_comment(self._post(
            self.path("issue_comments", ref=ref, number=number),
            self._issue_comment_body(body)))

    def _issue_comment_body(self, body: str) -> dict[str, Any]:
        return {"body": body}

    # -- webhooks ------------------------------------------------------------
    def list_webhooks(self, ref: str) -> list[dict[str, Any]]:
        return [self.parse_webhook(h) for h in
                self._items(self._get(self.path("webhooks", ref=ref)))]

    def create_webhook(self, ref: str, url: str,
                       events: list[str] | None = None) -> dict[str, Any]:
        return self.parse_webhook(self._post(
            self.path("webhook_create", ref=ref),
            self._webhook_create_body(url, events or ["push"])))

    def _webhook_create_body(self, url: str, events: list[str]) -> dict[str, Any]:
        raise NotImplementedError

    def delete_webhook(self, ref: str, hook_id: str | int) -> dict[str, Any]:
        self._delete(self.path("webhook", ref=ref, hook_id=hook_id))
        return {"ok": True, "provider": self.name, "hook_id": str(hook_id)}

    # -- releases --------------------------------------------------------------
    def list_releases(self, ref: str) -> list[dict[str, Any]]:
        return [self.parse_release(r) for r in
                self._items(self._get(self.path("releases", ref=ref)))]

    def get_release(self, ref: str, tag_or_id: str | int) -> dict[str, Any]:
        return self.parse_release(
            self._get(self.path("release", ref=ref, tag_or_id=tag_or_id)))

    def create_release(self, ref: str, tag: str, name: str = "",
                       body: str = "", draft: bool = False) -> dict[str, Any]:
        return self.parse_release(self._post(
            self.path("release_create", ref=ref),
            self._release_create_body(tag, name, body, draft)))

    def _release_create_body(self, tag: str, name: str, body: str,
                             draft: bool) -> dict[str, Any]:
        return {"tag_name": tag, "name": name or tag, "body": body, "draft": draft}

    # -- tags --------------------------------------------------------------------
    def list_tags(self, ref: str) -> list[dict[str, Any]]:
        return [self.parse_tag(t) for t in
                self._items(self._get(self.path("tags", ref=ref)))]

    def create_tag(self, ref: str, tag: str, sha: str,
                   message: str = "") -> dict[str, Any]:
        raise NotImplementedError

    # -- parsers (vendor payload -> common shape) ----------------------------------
    def parse_user(self, data: dict[str, Any]) -> dict[str, Any]:
        return {"provider": self.name, "login": str(data.get("login", "")),
                "id": data.get("id"), "url": str(data.get("url", ""))}

    def parse_repo(self, data: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    def parse_branch(self, data: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    def parse_commit(self, data: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    def parse_pr(self, data: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    def parse_review(self, data: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    def parse_check(self, data: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    def parse_issue(self, data: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    def parse_issue_comment(self, data: dict[str, Any]) -> dict[str, Any]:
        return {"provider": self.name, "id": data.get("id"),
                "body": str(data.get("body", ""))}

    def parse_webhook(self, data: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    def parse_release(self, data: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    def parse_tag(self, data: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError


# ===========================================================================
# GitHub
# ===========================================================================

class GitHubProvider(HostingProvider):
    """GitHub REST (docs.github.com/rest). Refs look like ``owner/repo``."""

    name = "github"
    default_base = "https://api.github.com"
    token_env = "GITHUB_TOKEN"

    PATHS = {
        "probe": "/user",
        "repo": "/repos/{ref}",
        "repos": "/user/repos",
        "repo_create": "/user/repos",
        "branches": "/repos/{ref}/branches",
        "branch": "/repos/{ref}/branches/{branch}",
        "branch_create": "/repos/{ref}/git/refs",
        "commits": "/repos/{ref}/commits",
        "commit": "/repos/{ref}/commits/{sha}",
        "prs": "/repos/{ref}/pulls",
        "pr": "/repos/{ref}/pulls/{number}",
        "pr_create": "/repos/{ref}/pulls",
        "pr_merge": "/repos/{ref}/pulls/{number}/merge",
        "reviews": "/repos/{ref}/pulls/{number}/reviews",
        "review_create": "/repos/{ref}/pulls/{number}/reviews",
        "checks": "/repos/{ref}/commits/{sha}/check-runs",
        "check": "/repos/{ref}/check-runs/{check_id}",
        "issues": "/repos/{ref}/issues",
        "issue": "/repos/{ref}/issues/{number}",
        "issue_create": "/repos/{ref}/issues",
        "issue_comments": "/repos/{ref}/issues/{number}/comments",
        "webhooks": "/repos/{ref}/hooks",
        "webhook": "/repos/{ref}/hooks/{hook_id}",
        "webhook_create": "/repos/{ref}/hooks",
        "releases": "/repos/{ref}/releases",
        "release": "/repos/{ref}/releases/{tag_or_id}",
        "release_create": "/repos/{ref}/releases",
        "tags": "/repos/{ref}/tags",
        "tag_create": "/repos/{ref}/git/refs",
    }

    def default_headers(self) -> dict[str, str]:
        h = super().default_headers()
        h.update({"Accept": "application/vnd.github+json",
                  "X-GitHub-Api-Version": "2022-11-28"})
        return h

    def _repo_create_body(self, name: str, kw: dict[str, Any]) -> dict[str, Any]:
        return {"name": name, "private": bool(kw.get("private", True)),
                "description": str(kw.get("description", "")),
                "auto_init": bool(kw.get("auto_init", False))}

    def create_branch(self, ref: str, branch: str, from_ref: str) -> dict[str, Any]:
        data = self._post(self.path("branch_create", ref=ref),
                          {"ref": f"refs/heads/{branch}", "sha": from_ref})
        return {"provider": "github", "ref": data.get("ref", f"refs/heads/{branch}"),
                "sha": (data.get("object") or {}).get("sha", from_ref)}

    def _pr_create_body(self, title: str, head: str, base: str,
                        body: str) -> dict[str, Any]:
        return {"title": title, "head": head, "base": base, "body": body}

    def merge_pr(self, ref: str, number: str | int, **kw: Any) -> dict[str, Any]:
        data = self._put(self.path("pr_merge", ref=ref, number=number),
                         {"merge_method": str(kw.get("method", "merge"))})
        return {"provider": "github", "merged": bool(data.get("merged")),
                "sha": str(data.get("sha", "")), "message": str(data.get("message", ""))}

    def create_review(self, ref: str, number: str | int, body: str,
                      event: str = "COMMENT",
                      comments: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {"body": body, "event": event.upper()}
        if comments:
            payload["comments"] = comments
        data = self._post(self.path("review_create", ref=ref, number=number), payload)
        return self.parse_review(data)

    def _webhook_create_body(self, url: str, events: list[str]) -> dict[str, Any]:
        return {"name": "web", "active": True, "events": events,
                "config": {"url": url, "content_type": "json"}}

    # -- parsers ---------------------------------------------------------
    def parse_repo(self, data: dict[str, Any]) -> dict[str, Any]:
        return {"provider": "github", "ref": str(data.get("full_name", "")),
                "name": str(data.get("name", "")),
                "default_branch": str(data.get("default_branch", "main")),
                "private": bool(data.get("private", True)),
                "url": str(data.get("html_url", "")),
                "description": str(data.get("description") or "")}

    def parse_branch(self, data: dict[str, Any]) -> dict[str, Any]:
        commit = data.get("commit") or {}
        return {"provider": "github", "name": str(data.get("name", "")),
                "sha": str(commit.get("sha", "")),
                "protected": bool(data.get("protected", False))}

    def parse_commit(self, data: dict[str, Any]) -> dict[str, Any]:
        inner = data.get("commit") or {}
        author = inner.get("author") or {}
        return {"provider": "github", "sha": str(data.get("sha", "")),
                "message": str(inner.get("message", "")).splitlines()[0:1] and
                str(inner.get("message", "")).splitlines()[0] or "",
                "author": str(author.get("name", "")),
                "date": str(author.get("date", "")),
                "url": str(data.get("html_url", ""))}

    def parse_pr(self, data: dict[str, Any]) -> dict[str, Any]:
        head, base = data.get("head") or {}, data.get("base") or {}
        user = data.get("user") or {}
        return {"provider": "github", "number": data.get("number"),
                "title": str(data.get("title", "")),
                "state": str(data.get("state", "")),
                "source": str(head.get("ref", "")), "target": str(base.get("ref", "")),
                "author": str(user.get("login", "")),
                "url": str(data.get("html_url", ""))}

    def parse_review(self, data: dict[str, Any]) -> dict[str, Any]:
        user = data.get("user") or {}
        return {"provider": "github", "id": data.get("id"),
                "author": str(user.get("login", "")),
                "state": str(data.get("state", "")),
                "body": str(data.get("body") or ""),
                "submitted_at": str(data.get("submitted_at", ""))}

    def parse_check(self, data: dict[str, Any]) -> dict[str, Any]:
        return {"provider": "github", "id": data.get("id"),
                "name": str(data.get("name", "")),
                "state": str(data.get("status", "")),
                "conclusion": str(data.get("conclusion") or ""),
                "url": str(data.get("html_url", ""))}

    def parse_issue(self, data: dict[str, Any]) -> dict[str, Any]:
        user = data.get("user") or {}
        return {"provider": "github", "number": data.get("number"),
                "title": str(data.get("title", "")),
                "state": str(data.get("state", "")),
                "labels": [str(l.get("name", "")) for l in data.get("labels", [])
                           if isinstance(l, dict)],
                "author": str(user.get("login", "")),
                "url": str(data.get("html_url", ""))}

    def parse_webhook(self, data: dict[str, Any]) -> dict[str, Any]:
        cfg = data.get("config") or {}
        return {"provider": "github", "id": data.get("id"),
                "url": str(cfg.get("url", "")),
                "events": list(data.get("events", [])),
                "active": bool(data.get("active", True))}

    def parse_release(self, data: dict[str, Any]) -> dict[str, Any]:
        return {"provider": "github", "id": data.get("id"),
                "tag": str(data.get("tag_name", "")),
                "name": str(data.get("name", "")),
                "body": str(data.get("body") or ""),
                "draft": bool(data.get("draft", False)),
                "prerelease": bool(data.get("prerelease", False)),
                "url": str(data.get("html_url", ""))}

    def parse_tag(self, data: dict[str, Any]) -> dict[str, Any]:
        commit = data.get("commit") or {}
        return {"provider": "github", "name": str(data.get("name", "")),
                "sha": str(commit.get("sha", "")), "message": ""}

    def create_tag(self, ref: str, tag: str, sha: str,
                   message: str = "") -> dict[str, Any]:
        data = self._post(self.path("tag_create", ref=ref),
                          {"ref": f"refs/tags/{tag}", "sha": sha})
        return {"provider": "github", "ref": data.get("ref", f"refs/tags/{tag}"),
                "sha": (data.get("object") or {}).get("sha", sha)}


# ===========================================================================
# GitLab
# ===========================================================================

class GitLabProvider(HostingProvider):
    """GitLab REST v4 (docs.gitlab.com/ee/api). Refs are ``group/project``
    paths (URL-encoded) or numeric ids."""

    name = "gitlab"
    default_base = "https://gitlab.com/api/v4"
    token_env = "GITLAB_TOKEN"

    PATHS = {
        "probe": "/user",
        "repo": "/projects/{ref}",
        "repos": "/projects",
        "repo_create": "/projects",
        "branches": "/projects/{ref}/repository/branches",
        "branch": "/projects/{ref}/repository/branches/{branch}",
        "branch_create": "/projects/{ref}/repository/branches",
        "commits": "/projects/{ref}/repository/commits",
        "commit": "/projects/{ref}/repository/commits/{sha}",
        "prs": "/projects/{ref}/merge_requests",
        "pr": "/projects/{ref}/merge_requests/{number}",
        "pr_create": "/projects/{ref}/merge_requests",
        "pr_merge": "/projects/{ref}/merge_requests/{number}/merge",
        "reviews": "/projects/{ref}/merge_requests/{number}/notes",
        "review_create": "/projects/{ref}/merge_requests/{number}/notes",
        "checks": "/projects/{ref}/pipelines",
        "check": "/projects/{ref}/pipelines/{check_id}",
        "issues": "/projects/{ref}/issues",
        "issue": "/projects/{ref}/issues/{number}",
        "issue_create": "/projects/{ref}/issues",
        "issue_comments": "/projects/{ref}/issues/{number}/notes",
        "webhooks": "/projects/{ref}/hooks",
        "webhook": "/projects/{ref}/hooks/{hook_id}",
        "webhook_create": "/projects/{ref}/hooks",
        "releases": "/projects/{ref}/releases",
        "release": "/projects/{ref}/releases/{tag_or_id}",
        "release_create": "/projects/{ref}/releases",
        "tags": "/projects/{ref}/repository/tags",
        "tag_create": "/projects/{ref}/repository/tags",
    }

    def encode_ref(self, ref: str) -> str:
        ref = str(ref).strip().strip("/")
        if ref.isdigit():
            return ref
        return urllib.parse.quote(ref, safe="")

    def auth_headers(self) -> dict[str, str]:
        return {"PRIVATE-TOKEN": self.require_token()}

    def _pr_state_param(self) -> str:
        return "state"

    def _issue_state_param(self) -> str:
        return "state"

    def _repo_create_body(self, name: str, kw: dict[str, Any]) -> dict[str, Any]:
        return {"name": name, "path": str(kw.get("path", name)),
                "description": str(kw.get("description", "")),
                "visibility": str(kw.get("visibility", "private")),
                "default_branch": str(kw.get("default_branch", "main"))}

    def create_branch(self, ref: str, branch: str, from_ref: str) -> dict[str, Any]:
        return self.parse_branch(self._post(
            self.path("branch_create", ref=ref),
            {"branch": branch, "ref": from_ref}))

    def _pr_create_body(self, title: str, head: str, base: str,
                        body: str) -> dict[str, Any]:
        return {"title": title, "source_branch": head, "target_branch": base,
                "description": body}

    def merge_pr(self, ref: str, number: str | int, **kw: Any) -> dict[str, Any]:
        data = self._put(self.path("pr_merge", ref=ref, number=number),
                         {"merge_when_pipeline_succeeds": False})
        return {"provider": "gitlab", "merged": str(data.get("state", "")) == "merged",
                "sha": str(data.get("merge_commit_sha") or data.get("sha", "")),
                "message": str(data.get("state", ""))}

    def create_review(self, ref: str, number: str | int, body: str,
                      event: str = "COMMENT",
                      comments: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        text = body if not comments else body + "\n" + "\n".join(
            f"- {c.get('file', '')}:{c.get('line', 0)} {c.get('message', '')}"
            for c in comments)
        data = self._post(self.path("review_create", ref=ref, number=number),
                          {"body": text})
        return self.parse_review(data)

    def _issue_create_body(self, title: str, body: str,
                           labels: list[str]) -> dict[str, Any]:
        return {"title": title, "description": body,
                "labels": ",".join(labels)}

    def _issue_comment_body(self, body: str) -> dict[str, Any]:
        return {"body": body}

    def _webhook_create_body(self, url: str, events: list[str]) -> dict[str, Any]:
        return {"url": url, "push_events": "push" in events,
                "merge_requests_events": any("merge" in e or "pull" in e or "pr" in e
                                             for e in events),
                "issues_events": "issues" in events,
                "enable_ssl_verification": True}

    def create_tag(self, ref: str, tag: str, sha: str,
                   message: str = "") -> dict[str, Any]:
        return self.parse_tag(self._post(
            self.path("tag_create", ref=ref),
            {"tag_name": tag, "ref": sha, "message": message}))

    # -- parsers ---------------------------------------------------------
    def parse_user(self, data: dict[str, Any]) -> dict[str, Any]:
        return {"provider": "gitlab", "login": str(data.get("username", "")),
                "id": data.get("id"), "url": str(data.get("web_url", ""))}

    def parse_repo(self, data: dict[str, Any]) -> dict[str, Any]:
        return {"provider": "gitlab", "ref": str(data.get("path_with_namespace", "")),
                "name": str(data.get("name", "")),
                "default_branch": str(data.get("default_branch", "main")),
                "private": str(data.get("visibility", "private")) != "public",
                "url": str(data.get("web_url", "")),
                "description": str(data.get("description") or "")}

    def parse_branch(self, data: dict[str, Any]) -> dict[str, Any]:
        commit = data.get("commit") or {}
        return {"provider": "gitlab", "name": str(data.get("name", "")),
                "sha": str(commit.get("id", "")),
                "protected": bool(data.get("protected", False))}

    def parse_commit(self, data: dict[str, Any]) -> dict[str, Any]:
        return {"provider": "gitlab", "sha": str(data.get("id", "")),
                "message": str(data.get("message", "")).splitlines()[0:1] and
                str(data.get("message", "")).splitlines()[0] or "",
                "author": str(data.get("author_name", "")),
                "date": str(data.get("created_at", "") or data.get("committed_date", "")),
                "url": str(data.get("web_url", ""))}

    def parse_pr(self, data: dict[str, Any]) -> dict[str, Any]:
        author = data.get("author") or {}
        return {"provider": "gitlab", "number": data.get("iid"),
                "title": str(data.get("title", "")),
                "state": str(data.get("state", "")),
                "source": str(data.get("source_branch", "")),
                "target": str(data.get("target_branch", "")),
                "author": str(author.get("username", "")),
                "url": str(data.get("web_url", ""))}

    def parse_review(self, data: dict[str, Any]) -> dict[str, Any]:
        author = data.get("author") or {}
        return {"provider": "gitlab", "id": data.get("id"),
                "author": str(author.get("username", "")),
                "state": "COMMENT", "body": str(data.get("body") or ""),
                "submitted_at": str(data.get("created_at", ""))}

    def parse_check(self, data: dict[str, Any]) -> dict[str, Any]:
        return {"provider": "gitlab", "id": data.get("id"),
                "name": str(data.get("ref", "")),
                "state": str(data.get("status", "")),
                "conclusion": str(data.get("status", "")),
                "url": str(data.get("web_url", ""))}

    def parse_issue(self, data: dict[str, Any]) -> dict[str, Any]:
        author = data.get("author") or {}
        labels = data.get("labels", [])
        return {"provider": "gitlab", "number": data.get("iid"),
                "title": str(data.get("title", "")),
                "state": str(data.get("state", "")),
                "labels": [str(x) for x in labels] if isinstance(labels, list) else [],
                "author": str(author.get("username", "")),
                "url": str(data.get("web_url", ""))}

    def parse_webhook(self, data: dict[str, Any]) -> dict[str, Any]:
        events = [k for k in ("push_events", "merge_requests_events",
                              "issues_events", "pipeline_events")
                  if data.get(k)]
        return {"provider": "gitlab", "id": data.get("id"),
                "url": str(data.get("url", "")), "events": events,
                "active": True}

    def parse_release(self, data: dict[str, Any]) -> dict[str, Any]:
        return {"provider": "gitlab", "id": data.get("tag_name"),
                "tag": str(data.get("tag_name", "")),
                "name": str(data.get("name", "")),
                "body": str(data.get("description") or ""),
                "draft": False, "prerelease": False,
                "url": str((data.get("_links") or {}).get("self", ""))}

    def parse_tag(self, data: dict[str, Any]) -> dict[str, Any]:
        commit = data.get("commit") or {}
        return {"provider": "gitlab", "name": str(data.get("name", "")),
                "sha": str(commit.get("id", "")),
                "message": str(data.get("message") or "")}


# ===========================================================================
# Bitbucket Cloud
# ===========================================================================

class BitbucketProvider(HostingProvider):
    """Bitbucket Cloud 2.0 (developer.atlassian.com/cloud/bitbucket/rest).
    Refs look like ``workspace/repo-slug``. Bitbucket has no releases API;
    releases map to the downloads list (read-only)."""

    name = "bitbucket"
    default_base = "https://api.bitbucket.org/2.0"
    token_env = "BITBUCKET_TOKEN"

    PATHS = {
        "probe": "/user",
        "repo": "/repositories/{ref}",
        "repos": "/repositories",
        "repo_create": "/repositories/{ref}",
        "branches": "/repositories/{ref}/refs/branches",
        "branch": "/repositories/{ref}/refs/branches/{branch}",
        "branch_create": "/repositories/{ref}/refs/branches",
        "commits": "/repositories/{ref}/commits",
        "commit": "/repositories/{ref}/commit/{sha}",
        "prs": "/repositories/{ref}/pullrequests",
        "pr": "/repositories/{ref}/pullrequests/{number}",
        "pr_create": "/repositories/{ref}/pullrequests",
        "pr_merge": "/repositories/{ref}/pullrequests/{number}/merge",
        "reviews": "/repositories/{ref}/pullrequests/{number}/comments",
        "review_create": "/repositories/{ref}/pullrequests/{number}/comments",
        "checks": "/repositories/{ref}/commit/{sha}/statuses",
        "check": "/repositories/{ref}/commit/{sha}/statuses/build/{check_id}",
        "issues": "/repositories/{ref}/issues",
        "issue": "/repositories/{ref}/issues/{number}",
        "issue_create": "/repositories/{ref}/issues",
        "issue_comments": "/repositories/{ref}/issues/{number}/comments",
        "webhooks": "/repositories/{ref}/hooks",
        "webhook": "/repositories/{ref}/hooks/{hook_id}",
        "webhook_create": "/repositories/{ref}/hooks",
        "releases": "/repositories/{ref}/downloads",
        "release": "/repositories/{ref}/downloads/{tag_or_id}",
        "release_create": "/repositories/{ref}/downloads",
        "tags": "/repositories/{ref}/refs/tags",
        "tag_create": "/repositories/{ref}/refs/tags",
    }

    def _pr_state_param(self) -> str:
        return "state"

    def _issue_state_param(self) -> str:
        return "state"

    def create_repo(self, name: str, **kw: Any) -> dict[str, Any]:
        ref = str(kw.get("ref") or name)
        return self.parse_repo(self._post(
            self.path("repo_create", ref=ref),
            {"scm": "git", "is_private": bool(kw.get("private", True)),
             "description": str(kw.get("description", ""))}))

    def _repo_create_body(self, name: str, kw: dict[str, Any]) -> dict[str, Any]:
        return {"scm": "git", "is_private": True}

    def create_branch(self, ref: str, branch: str, from_ref: str) -> dict[str, Any]:
        return self.parse_branch(self._post(
            self.path("branch_create", ref=ref),
            {"name": branch, "target": {"hash": from_ref}}))

    def _pr_create_body(self, title: str, head: str, base: str,
                        body: str) -> dict[str, Any]:
        return {"title": title, "description": body,
                "source": {"branch": {"name": head}},
                "destination": {"branch": {"name": base}}}

    def merge_pr(self, ref: str, number: str | int, **kw: Any) -> dict[str, Any]:
        data = self._post(self.path("pr_merge", ref=ref, number=number),
                          {"merge_strategy": str(kw.get("method", "merge_commit"))})
        return {"provider": "bitbucket",
                "merged": str(data.get("state", "")) == "MERGED",
                "sha": str((data.get("merge_commit") or {}).get("hash", "")),
                "message": str(data.get("state", ""))}

    def create_review(self, ref: str, number: str | int, body: str,
                      event: str = "COMMENT",
                      comments: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        text = body if not comments else body + "\n" + "\n".join(
            f"- {c.get('file', '')}:{c.get('line', 0)} {c.get('message', '')}"
            for c in comments)
        data = self._post(self.path("review_create", ref=ref, number=number),
                          {"content": {"raw": text}})
        return self.parse_review(data)

    def _issue_create_body(self, title: str, body: str,
                           labels: list[str]) -> dict[str, Any]:
        return {"title": title, "content": {"raw": body},
                "kind": "bug" if labels and "bug" in labels else "task"}

    def _issue_comment_body(self, body: str) -> dict[str, Any]:
        return {"content": {"raw": body}}

    def _webhook_create_body(self, url: str, events: list[str]) -> dict[str, Any]:
        evs = events or ["repo:push"]
        return {"url": url, "active": True, "events": evs,
                "description": "genesis webhook"}

    def create_release(self, ref: str, tag: str, name: str = "",
                       body: str = "", draft: bool = False) -> dict[str, Any]:
        raise ProviderError("bitbucket has no releases API; "
                            "releases map to read-only /downloads entries")

    def create_tag(self, ref: str, tag: str, sha: str,
                   message: str = "") -> dict[str, Any]:
        raise ProviderError("bitbucket tags are created via git push, "
                            "not the 2.0 REST API")

    # -- parsers ---------------------------------------------------------
    def parse_user(self, data: dict[str, Any]) -> dict[str, Any]:
        links = data.get("links") or {}
        return {"provider": "bitbucket",
                "login": str(data.get("nickname") or data.get("username", "")),
                "id": data.get("account_id") or data.get("uuid"),
                "url": str((links.get("html") or {}).get("href", ""))}

    def parse_repo(self, data: dict[str, Any]) -> dict[str, Any]:
        main = data.get("mainbranch") or {}
        links = data.get("links") or {}
        return {"provider": "bitbucket",
                "ref": str(data.get("full_name", "")),
                "name": str(data.get("slug") or data.get("name", "")),
                "default_branch": str(main.get("name", "main")),
                "private": bool(data.get("is_private", True)),
                "url": str((links.get("html") or {}).get("href", "")),
                "description": str(data.get("description") or "")}

    def parse_branch(self, data: dict[str, Any]) -> dict[str, Any]:
        target = data.get("target") or {}
        return {"provider": "bitbucket", "name": str(data.get("name", "")),
                "sha": str(target.get("hash", "")),
                "protected": False}

    def parse_commit(self, data: dict[str, Any]) -> dict[str, Any]:
        author = data.get("author") or {}
        user = author.get("user") or {}
        return {"provider": "bitbucket", "sha": str(data.get("hash", "")),
                "message": str(data.get("message", "")).splitlines()[0:1] and
                str(data.get("message", "")).splitlines()[0] or "",
                "author": str(user.get("nickname") or author.get("raw", "")),
                "date": str(data.get("date", "")),
                "url": str((data.get("links") or {}).get("html", {}).get("href", ""))
                if isinstance((data.get("links") or {}).get("html"), dict) else ""}

    def parse_pr(self, data: dict[str, Any]) -> dict[str, Any]:
        src = (data.get("source") or {}).get("branch") or {}
        dst = (data.get("destination") or {}).get("branch") or {}
        author = data.get("author") or {}
        links = data.get("links") or {}
        return {"provider": "bitbucket", "number": data.get("id"),
                "title": str(data.get("title", "")),
                "state": str(data.get("state", "")),
                "source": str(src.get("name", "")), "target": str(dst.get("name", "")),
                "author": str(author.get("nickname", "")),
                "url": str((links.get("html") or {}).get("href", ""))}

    def parse_review(self, data: dict[str, Any]) -> dict[str, Any]:
        user = data.get("user") or {}
        content = data.get("content") or {}
        links = data.get("links") or {}
        return {"provider": "bitbucket", "id": data.get("id"),
                "author": str(user.get("nickname", "")),
                "state": "COMMENT", "body": str(content.get("raw", "")),
                "submitted_at": str(data.get("created_on", "")),
                "url": str((links.get("html") or {}).get("href", ""))}

    def parse_check(self, data: dict[str, Any]) -> dict[str, Any]:
        return {"provider": "bitbucket", "id": data.get("key"),
                "name": str(data.get("name", "")),
                "state": str(data.get("state", "")),
                "conclusion": str(data.get("state", "")),
                "url": str(data.get("url", ""))}

    def parse_issue(self, data: dict[str, Any]) -> dict[str, Any]:
        content = data.get("content") or {}
        reporter = data.get("reporter") or {}
        links = data.get("links") or {}
        return {"provider": "bitbucket", "number": data.get("id"),
                "title": str(data.get("title", "")),
                "state": str(data.get("state", "")),
                "labels": [str(data.get("kind", ""))],
                "author": str(reporter.get("nickname", "")),
                "url": str((links.get("html") or {}).get("href", "")),
                "body": str(content.get("raw", ""))}

    def parse_issue_comment(self, data: dict[str, Any]) -> dict[str, Any]:
        content = data.get("content") or {}
        return {"provider": "bitbucket", "id": data.get("id"),
                "body": str(content.get("raw", ""))}

    def parse_webhook(self, data: dict[str, Any]) -> dict[str, Any]:
        return {"provider": "bitbucket", "id": data.get("uuid"),
                "url": str(data.get("url", "")),
                "events": list(data.get("events", [])),
                "active": bool(data.get("active", True))}

    def parse_release(self, data: dict[str, Any]) -> dict[str, Any]:
        links = data.get("links") or {}
        return {"provider": "bitbucket", "id": data.get("name"),
                "tag": str(data.get("name", "")), "name": str(data.get("name", "")),
                "body": "", "draft": False, "prerelease": False,
                "url": str((links.get("self") or {}).get("href", ""))}

    def parse_tag(self, data: dict[str, Any]) -> dict[str, Any]:
        target = data.get("target") or {}
        return {"provider": "bitbucket", "name": str(data.get("name", "")),
                "sha": str(target.get("hash", "")), "message": ""}


PROVIDERS: dict[str, type[HostingProvider]] = {
    "github": GitHubProvider,
    "gitlab": GitLabProvider,
    "bitbucket": BitbucketProvider,
}


def provider_names() -> list[str]:
    """Supported provider names (selection key)."""
    return sorted(PROVIDERS)


def get_provider(name: str, token: str | None = None,
                 base_url: str | None = None,
                 timeout_s: int = 15) -> HostingProvider:
    """Select a provider by name. Raises ValueError for unknown names."""
    key = str(name or "").strip().lower()
    try:
        cls = PROVIDERS[key]
    except KeyError:
        raise ValueError(f"unknown hosting provider {name!r} "
                         f"(expected one of {sorted(PROVIDERS)})")
    return cls(token=token, base_url=base_url, timeout_s=timeout_s)
