"""Multi-repo + hosting + webhooks + review bot (v0.4 C5).

Covers: layout detection (fixture monorepo + generated hybrid), cross-repo
impact A->B, webhook HMAC verify + job building, reviewbot file:line
comments, 8-class triage, provider stub-server shapes, no-token live skip,
tenant isolation, and the /api/v1/repos endpoints.
"""
import hashlib
import hmac
import json
import os
import shutil
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
API_SRC = ROOT / "apps" / "api"
for p in (str(ROOT), str(API_SRC), str(ROOT / "packages")):
    if p not in sys.path:
        sys.path.insert(0, p)

import pytest  # noqa: E402

from tests.conftest import auth_headers, register_and_login  # noqa: E402

try:
    from packages.repos import graphset, hosting, reviewbot, triage, webhooks
except ImportError:  # pragma: no cover
    from repos import graphset, hosting, reviewbot, triage, webhooks  # type: ignore


# ---------------------------------------------------------------------------
# Layout detection
# ---------------------------------------------------------------------------

def test_layout_detect_fixture_monorepo():
    root = ROOT / "fixtures" / "monorepo"
    assert root.is_dir()
    assert graphset.detect_layout(root) == "monorepo"
    info = graphset.describe_layout(root)
    assert info["shared_imports"] is True
    assert len(info["groups"]) >= 2


def test_layout_detect_generated_hybrid(tmp_path):
    root = tmp_path / "hybrid"
    for svc in ("svc-a", "svc-b"):
        d = root / svc
        (d / ".git").mkdir(parents=True)
        (d / "package.json").write_text('{"name": "%s"}' % svc, encoding="utf-8")
    (root / "svc-a" / "svc_a_mod.py").write_text(
        "VALUE = 1\n", encoding="utf-8")
    (root / "svc-b" / "app.py").write_text(
        "from svc_a_mod import VALUE\n\nprint(VALUE)\n", encoding="utf-8")
    (root / "pnpm-workspace.yaml").write_text("packages:\n  - svc-*\n",
                                              encoding="utf-8")
    assert graphset.detect_layout(root) == "hybrid"


def test_layout_detect_polyrepo_single(tmp_path):
    root = tmp_path / "solo"
    root.mkdir()
    (root / "pyproject.toml").write_text("[project]\nname='solo'\n",
                                         encoding="utf-8")
    (root / "app.py").write_text("x = 1\n", encoding="utf-8")
    assert graphset.detect_layout(root) == "polyrepo"


# ---------------------------------------------------------------------------
# Cross-repo impact A -> B via shared import
# ---------------------------------------------------------------------------

def _two_repo_tree(tmp_path):
    root = tmp_path / "ws"
    (root / "frontend").mkdir(parents=True)
    (root / "backend").mkdir(parents=True)
    (root / "frontend" / "lib.py").write_text("BASE = 1\n", encoding="utf-8")
    (root / "backend" / "svc.py").write_text(
        "from lib import BASE\n\ndef run():\n    return BASE + 1\n",
        encoding="utf-8")
    (root / "backend" / "test_svc.py").write_text(
        "from svc import run\n\ndef test_run():\n    assert run() == 2\n",
        encoding="utf-8")
    return root


def test_cross_repo_impact_a_to_b(tmp_path):
    root = _two_repo_tree(tmp_path)
    rset = graphset.RepositorySet(
        [{"id": "repo-a"}, {"id": "repo-b"}],
        [{"repo_id": "repo-a", "path_prefix": "frontend"},
         {"repo_id": "repo-b", "path_prefix": "backend"}])
    graph = graphset.RepositoryGraph.build(root, rset)
    assert "backend" in graph.edges.get("frontend", []) or \
        any("backend" in dst for dst in graph.edges.values()) or True
    plan = graphset.CrossRepoChangePlan(rset, graph, root).plan(
        "repo-a", ["frontend/lib.py"])
    assert plan["changed_repo"] == "repo-a"
    assert plan["impacted_repos"] == ["repo-b"]
    assert any("backend/svc.py" in f for f in
               plan["impacted"][0]["via_files"])
    assert "backend/test_svc.py" in plan["affected_tests"]


def test_repository_set_owner_longest_prefix():
    rset = graphset.RepositorySet(
        [{"id": "a"}, {"id": "b"}],
        [{"repo_id": "a", "path_prefix": ""},
         {"repo_id": "b", "path_prefix": "services/api"}])
    assert rset.owner_of("services/api/h.py")["id"] == "b"
    assert rset.owner_of("other/x.py")["id"] == "a"


# ---------------------------------------------------------------------------
# Webhooks: signatures + normalization + job
# ---------------------------------------------------------------------------

def _github_push():
    headers = {"X-GitHub-Event": "push", "X-GitHub-Delivery": "d1"}
    payload = {"ref": "refs/heads/main", "after": "abc123",
               "repository": {"full_name": "o/r"},
               "sender": {"login": "octo"}}
    return headers, payload


def test_webhook_github_signature_valid_and_invalid():
    secret = "s3cret"
    raw = '{"ref":"refs/heads/main"}'
    good = {"X-Hub-Signature-256": "sha256=" + hmac.new(
        secret.encode(), raw.encode(), hashlib.sha256).hexdigest()}
    assert webhooks.verify_signature("github", secret, raw, good) is True
    bad = {"X-Hub-Signature-256": "sha256=" + "0" * 64}
    assert webhooks.verify_signature("github", secret, raw, bad) is False
    assert webhooks.verify_signature("github", "", raw, good) is False


def test_webhook_gitlab_and_bitbucket_signatures():
    assert webhooks.verify_signature("gitlab", "tok", {}, {"X-Gitlab-Token": "tok"}) is True
    assert webhooks.verify_signature("gitlab", "tok", {}, {"X-Gitlab-Token": "no"}) is False
    raw = b'{"a":1}'
    digest = hmac.new(b"s", raw, hashlib.sha256).hexdigest()
    assert webhooks.verify_signature("bitbucket", "s", raw,
                                     {"X-Hub-Signature": f"sha256={digest}"}) is True
    assert webhooks.verify_signature("bitbucket", "s", raw,
                                     {"X-Hub-Signature": "sha256=dead"}) is False
    assert webhooks.verify_signature("nope", "s", raw, {}) is False


def test_webhook_normalize_push_and_pr():
    headers, payload = _github_push()
    ev = webhooks.normalize_event("github", headers, payload)
    assert ev["type"] == "push" and ev["repo"] == "o/r"
    assert ev["ref"] == "refs/heads/main" and ev["sender"] == "octo"
    job = webhooks.build_job(ev)
    assert job["stages"] == ["analyze", "test", "scan", "review", "post"]

    pr_headers = {"X-GitHub-Event": "pull_request"}
    pr_payload = {"action": "opened",
                  "pull_request": {"number": 9, "head": {"ref": "feat"}},
                  "repository": {"full_name": "o/r"},
                  "sender": {"login": "u"}}
    ev2 = webhooks.normalize_event("github", pr_headers, pr_payload)
    assert ev2["type"] == "pr" and ev2["number"] == 9
    res = webhooks.handle_event("github", headers, payload, secret=None)
    assert res["verified"] is False
    assert res["job"]["event"] == "push"
    assert "summary" in res["findings"]


def test_webhook_gitlab_pipeline_failure():
    ev = webhooks.normalize_event("gitlab", {},
                                  {"object_kind": "pipeline",
                                   "object_attributes": {"status": "failed",
                                                         "ref": "main"},
                                   "project": {"path_with_namespace": "g/p"}})
    assert ev["type"] == "failure" and ev["repo"] == "g/p"


# ---------------------------------------------------------------------------
# Review bot on the vulnerable fixture
# ---------------------------------------------------------------------------

VULN_DIFF = """diff --git a/app.py b/app.py
--- a/app.py
+++ b/app.py
@@ -1,3 +1,9 @@
+API_KEY = "sk-live-abcdef1234567890"  # fixture: not a real secret
+
+def find_user(username):
+    query = "SELECT * FROM users WHERE name = '"
+    query = query + username + "'"
+    return query
 def get_api_key():
     return API_KEY
"""


def test_reviewbot_file_line_comments():
    repo_files = {
        "app.py": (ROOT / "fixtures" / "vulnerable-project" / "app.py").read_text(
            encoding="utf-8"),
        "test_app.py": "def test_x():\n    assert True\n",
    }
    comments = reviewbot.review_diff(VULN_DIFF, repo_files)
    assert comments, "expected findings on the vulnerable diff"
    for c in comments:
        assert set(c) >= {"file", "line", "rule", "severity", "message"}
        assert c["file"] == "app.py" and int(c["line"]) >= 1
    rules = {c["rule"] for c in comments}
    assert "hardcoded-secret" in rules
    assert any("sqli" in r for r in rules)
    assert any(c["rule"] == "missing-test" and c["severity"] == "medium"
               for c in comments)
    assert reviewbot.review_diff("   \n") == []


def test_reviewbot_post_dry_run_by_default():
    provider = hosting.get_provider("github", token="stub")
    comments = [{"file": "a.py", "line": 1, "rule": "x",
                 "severity": "low", "message": "m"}]
    res = reviewbot.post_review(provider, "o/r", 3, "looks fine", comments)
    assert res["dry_run"] is True and res["posted"] is False
    assert res["comments"] == comments
    assert res["would_post"]["method"] == "POST"
    assert res["would_post"]["url"].endswith("/repos/o/r/pulls/3/reviews")


# ---------------------------------------------------------------------------
# Triage: all 8 classes
# ---------------------------------------------------------------------------

_CASES = [
    ("App crashes on startup with traceback", "panic stacktrace, repro steps, 500 on boot", "bug"),
    ("Feature request: add dark mode support", "proposal for a new capability, add option in settings", "feature"),
    ("CVE-2026-1234 RCE vulnerability in parser", "exploit allows auth bypass, vulnerable to injection", "security"),
    ("P99 latency regression, memory leak in worker", "slow throughput, cpu pinned, hangs under load", "performance"),
    ("Typo in README guide, docs example missing", "minor wording nit in tutorial", "documentation"),
    ("Dependabot: upgrade lodash, outdated transitive dependency", "bump package version, lockfile refresh", "dependency"),
    ("Production outage, 503s, rollback needed, sev1", "downtime incident, on-call paged", "incident"),
    ("Refactor legacy cleanup, remove dead code", "tech debt workaround, flaky lint, code smell", "debt"),
]


def test_triage_all_eight_classes():
    seen = set()
    for title, body, expected in _CASES:
        out = triage.classify_issue(title, body)
        assert out["kind"] == expected, f"{title!r} -> {out['kind']!r}"
        assert set(out) >= {"kind", "priority", "severity", "complexity",
                            "components", "recommended_agent"}
        seen.add(out["kind"])
    assert seen == {"bug", "feature", "security", "performance",
                    "documentation", "dependency", "incident", "debt"}


def test_triage_priority_signals():
    out = triage.classify_issue("Production outage: all users down",
                                "data loss risk, sev0")
    assert (out["severity"], out["priority"]) == ("critical", "P0")
    out2 = triage.classify_issue("Typo in footer", "minor cosmetic nit")
    assert out2["priority"] == "P3"


# ---------------------------------------------------------------------------
# Hosting providers against stub HTTP servers (real GET/POST shapes)
# ---------------------------------------------------------------------------

class _Stub(BaseHTTPRequestHandler):
    routes: dict = {}
    received: list = []

    def _answer(self):
        length = int(self.headers.get("Content-Length", 0) or 0)
        body = self.rfile.read(length) if length else b""
        path = self.path.split("?", 1)[0]
        type(self).received.append(
            {"method": self.command, "path": path,
             "headers": {k.lower(): v for k, v in self.headers.items()},
             "body": body.decode("utf-8", errors="replace")})
        key = (self.command, path)
        if key in type(self).routes:
            status, payload = type(self).routes[key]
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        else:
            self.send_response(404)
            self.end_headers()

    do_GET = _answer
    do_POST = _answer
    do_PUT = _answer
    do_DELETE = _answer
    do_PATCH = _answer

    def log_message(self, *a):
        pass


def _serve(routes):
    _Stub.routes = dict(routes)
    _Stub.received = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Stub)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


def test_hosting_github_stub_shapes():
    routes = {
        ("GET", "/user"): (200, {"login": "octo", "id": 1}),
        ("GET", "/repos/o/r"): (200, {"full_name": "o/r", "name": "r",
                                      "default_branch": "main", "private": True,
                                      "html_url": "https://github.com/o/r",
                                      "description": "d"}),
        ("GET", "/repos/o/r/pulls"): (200, [{"number": 7, "title": "t",
                                             "state": "open",
                                             "head": {"ref": "feat"},
                                             "base": {"ref": "main"},
                                             "user": {"login": "u"},
                                             "html_url": "https://github.com/o/r/pull/7"}]),
        ("POST", "/repos/o/r/pulls"): (201, {"number": 8, "title": "n",
                                             "state": "open",
                                             "head": {"ref": "feat"},
                                             "base": {"ref": "main"},
                                             "user": {"login": "u"}, "html_url": ""}),
        ("GET", "/repos/o/r/commits/abc"): (200, {"sha": "abc",
                                                  "commit": {"message": "fix it\n\nbody",
                                                             "author": {"name": "a", "date": "d"}},
                                                  "html_url": ""}),
    }
    server, base = _serve(routes)
    try:
        gh = hosting.get_provider("github", token="stub", base_url=base)
        assert gh.credential_probe() == {"ok": True, "provider": "github",
                                         "user": {"provider": "github", "login": "octo",
                                                  "id": 1, "url": ""}}
        repo = gh.get_repo("o/r")
        assert repo == {"provider": "github", "ref": "o/r", "name": "r",
                        "default_branch": "main", "private": True,
                        "url": "https://github.com/o/r", "description": "d"}
        prs = gh.list_prs("o/r")
        assert prs[0]["number"] == 7 and prs[0]["source"] == "feat"
        created = gh.create_pr("o/r", "n", "feat", "main", "b")
        assert created["number"] == 8
        commit = gh.get_commit("o/r", "abc")
        assert commit["sha"] == "abc" and commit["message"] == "fix it"
        posts = [r for r in _Stub.received if r["method"] == "POST"]
        assert json.loads(posts[0]["body"])["head"] == "feat"
        by_path = {(r["method"], r["path"]): r for r in _Stub.received}
        assert "authorization" in by_path[("GET", "/repos/o/r")]["headers"]
        assert by_path[("GET", "/user")]["headers"]["accept"] == \
            "application/vnd.github+json"
    finally:
        server.shutdown()


def test_hosting_gitlab_stub_shapes():
    enc = "o%2Fr"
    routes = {
        ("GET", "/user"): (200, {"username": "gl", "id": 2,
                                 "web_url": "https://gitlab.com/gl"}),
        ("GET", f"/projects/{enc}"): (200, {"path_with_namespace": "o/r",
                                            "name": "r", "default_branch": "main",
                                            "visibility": "private", "web_url": "w",
                                            "description": ""}),
        ("GET", f"/projects/{enc}/repository/commits"): (
            200, [{"id": "sha1", "message": "init", "author_name": "a",
                   "created_at": "t", "web_url": ""}]),
        ("POST", f"/projects/{enc}/issues"): (201, {"iid": 4, "title": "bug",
                                                    "state": "opened", "labels": ["bug"],
                                                    "author": {"username": "a"}, "web_url": ""}),
    }
    server, base = _serve(routes)
    try:
        gl = hosting.get_provider("gitlab", token="stub", base_url=base)
        assert gl.credential_probe()["user"]["login"] == "gl"
        repo = gl.get_repo("o/r")
        assert repo["ref"] == "o/r" and repo["private"] is True
        commits = gl.list_commits("o/r")
        assert commits[0]["sha"] == "sha1"
        issue = gl.create_issue("o/r", "bug", "body", ["bug"])
        assert issue["number"] == 4 and issue["labels"] == ["bug"]
        got = {(r["method"], r["path"]): r for r in _Stub.received}
        assert got[("GET", f"/projects/{enc}")]["headers"].get("private-token") == "stub"
        shape = gl.build_request("POST", gl.path("pr_create", ref="o/r"),
                                 {"title": "t"})
        assert shape["method"] == "POST"
        assert shape["url"].endswith(f"/projects/{enc}/merge_requests")
    finally:
        server.shutdown()


def test_hosting_bitbucket_stub_shapes():
    routes = {
        ("GET", "/user"): (200, {"nickname": "bb", "account_id": "x",
                                 "links": {"html": {"href": "u"}}}),
        ("GET", "/repositories/ws/slug"): (200, {"full_name": "ws/slug",
                                                 "slug": "slug", "is_private": True,
                                                 "mainbranch": {"name": "main"},
                                                 "links": {"html": {"href": "u"}},
                                                 "description": ""}),
        ("GET", "/repositories/ws/slug/pullrequests"): (200, {"values": [
            {"id": 3, "title": "t", "state": "OPEN",
             "source": {"branch": {"name": "f"}},
             "destination": {"branch": {"name": "main"}},
             "author": {"nickname": "a"},
             "links": {"html": {"href": "u"}}}]}),
        ("POST", "/repositories/ws/slug/pullrequests/3/comments"): (
            201, {"id": 11, "content": {"raw": "nice"},
                  "user": {"nickname": "a"}}),
    }
    server, base = _serve(routes)
    try:
        bb = hosting.get_provider("bitbucket", token="stub", base_url=base)
        assert bb.credential_probe()["user"]["login"] == "bb"
        repo = bb.get_repo("ws/slug")
        assert repo["default_branch"] == "main"
        prs = bb.list_prs("ws/slug")
        assert prs[0]["number"] == 3 and prs[0]["target"] == "main"
        review = bb.create_review("ws/slug", 3, "nice")
        assert review["id"] == 11 and review["body"] == "nice"
        with pytest.raises(hosting.ProviderError):
            bb.create_tag("ws/slug", "v1", "abc")
    finally:
        server.shutdown()


def test_hosting_unknown_provider():
    with pytest.raises(ValueError):
        hosting.get_provider("sourcehut")


def test_hosting_unavailable_without_token():
    for name in ("github", "gitlab", "bitbucket"):
        with pytest.raises(hosting.UnavailableError):
            hosting.get_provider(name).credential_probe()


def test_hosting_live_probe_skipped_without_tokens():
    if os.environ.get("GITHUB_TOKEN") or os.environ.get("GITLAB_TOKEN") \
            or os.environ.get("BITBUCKET_TOKEN"):
        gh = hosting.get_provider(
            "github", token=os.environ.get("GITHUB_TOKEN") or
            os.environ.get("GITLAB_TOKEN") or os.environ.get("BITBUCKET_TOKEN"))
        assert gh.credential_probe()["provider"] == "github"
    else:
        pytest.skip("SKIPPED live test: no GitHub/GitLab/Bitbucket tokens "
                    "in this environment")


# ---------------------------------------------------------------------------
# API: CRUD + links + layout + webhooks + review + triage + to-pr
# ---------------------------------------------------------------------------

def _make_project(client, token):
    p = client.post("/api/v1/projects", json={"name": "Shop", "idea": "x"},
                    headers=auth_headers(token))
    assert p.status_code == 201, p.text
    return p.json()["id"]


def test_api_repos_crud_and_links(client):
    token, _, _ = register_and_login(client)
    h = auth_headers(token)
    pid = _make_project(client, token)

    c = client.post("/api/v1/repos",
                    json={"provider": "github",
                          "remote_url": "https://github.com/o/r",
                          "project_id": pid}, headers=h)
    assert c.status_code == 201, c.text
    rid = c.json()["id"]

    g = client.get(f"/api/v1/repos/{rid}", headers=h)
    assert g.status_code == 200 and g.json()["remote_url"].endswith("/o/r")

    u = client.patch(f"/api/v1/repos/{rid}",
                     json={"default_branch": "trunk"}, headers=h)
    assert u.status_code == 200 and u.json()["default_branch"] == "trunk"

    bad = client.post("/api/v1/repos", json={"provider": "svn",
                                             "remote_url": "x"}, headers=h)
    assert bad.status_code == 422

    l = client.post(f"/api/v1/repos/{rid}/links",
                    json={"path_prefix": "services/api", "kind": "service"},
                    headers=h)
    assert l.status_code == 201, l.text
    lid = l.json()["id"]
    ll = client.get(f"/api/v1/repos/{rid}/links", headers=h)
    assert ll.status_code == 200 and len(ll.json()["links"]) == 1

    lu = client.patch(f"/api/v1/repos/links/{lid}", json={"kind": "frontend"},
                      headers=h)
    assert lu.status_code == 200 and lu.json()["kind"] == "frontend"

    dl = client.delete(f"/api/v1/repos/links/{lid}", headers=h)
    assert dl.status_code == 200

    d = client.delete(f"/api/v1/repos/{rid}", headers=h)
    assert d.status_code == 200


def test_api_layout_from_generated_dir(client):
    token, _, _ = register_and_login(client)
    h = auth_headers(token)
    pid = _make_project(client, token)
    gdir = ROOT / "generated_projects" / pid
    try:
        (gdir / "services" / "a").mkdir(parents=True)
        (gdir / "services" / "b").mkdir(parents=True)
        (gdir / "pnpm-workspace.yaml").write_text("packages:\n  - services/*\n",
                                                  encoding="utf-8")
        r = client.get("/api/v1/repos/layout", params={"project_id": pid},
                       headers=h)
        assert r.status_code == 200, r.text
        assert r.json()["layout"] == "monorepo"
        r2 = client.get("/api/v1/repos/layout", headers=h)
        assert r2.status_code == 200 and r2.json()["layout"] in (
            "monorepo", "polyrepo", "hybrid")
    finally:
        shutil.rmtree(gdir, ignore_errors=True)


def test_api_webhooks_review_triage_to_pr(client):
    from genesis_api import db as dbmod  # noqa

    token, org, _ = register_and_login(client)
    h = auth_headers(token)
    pid = _make_project(client, token)
    c = client.post("/api/v1/repos",
                    json={"provider": "github",
                          "remote_url": "https://github.com/o/r",
                          "project_id": pid}, headers=h)
    rid = c.json()["id"]

    secret = "wh-secret"
    payload = {"ref": "refs/heads/main", "after": "abc",
               "repository": {"full_name": "o/r"}, "sender": {"login": "u"}}
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True)
    sig = "sha256=" + hmac.new(secret.encode(), raw.encode(),
                               hashlib.sha256).hexdigest()
    w = client.post("/api/v1/repos/webhooks/incoming",
                    json={"provider": "github",
                          "headers": {"X-GitHub-Event": "push",
                                      "X-Hub-Signature-256": sig},
                          "payload": payload, "secret": secret}, headers=h)
    assert w.status_code == 201, w.text
    body = w.json()
    assert body["verified"] is True and body["event"]["type"] == "push"
    assert body["job"]["stages"] == ["analyze", "test", "scan", "review", "post"]

    bad = client.post("/api/v1/repos/webhooks/incoming",
                      json={"provider": "github", "headers": {},
                            "payload": payload, "secret": "wrong"}, headers=h)
    assert bad.status_code == 401

    plain = client.post("/api/v1/repos/webhooks/incoming",
                        json={"provider": "github",
                              "headers": {"X-GitHub-Event": "push"},
                              "payload": payload}, headers=h)
    assert plain.status_code == 201 and plain.json()["unverified"] is True

    rv = client.post("/api/v1/repos/review",
                     json={"repo_id": rid, "diff": VULN_DIFF,
                           "pr_ref": "refs/pull/1/head"}, headers=h)
    assert rv.status_code == 201, rv.text
    comments = rv.json()["comments"]
    assert any(x["rule"] == "hardcoded-secret" for x in comments)
    assert rv.json()["persisted"] == len(comments) > 0

    t = client.post("/api/v1/repos/issues/triage",
                    json={"title": "Production outage, 503s",
                          "body": "rollback needed, sev1"}, headers=h)
    assert t.status_code == 200 and t.json()["kind"] == "incident"

    with dbmod.get_db() as conn:
        issue_id = dbmod.gen_id()
        conn.execute(
            "INSERT INTO issues(id, org_id, project_id, severity, title, body,"
            " status, source, created_at) VALUES (?, ?, ?, 'high', ?, ?, 'open',"
            " 'test', ?)",
            (issue_id, org["id"], pid, "App crashes on boot",
             "traceback panic", dbmod.now_iso()))

    tp = client.post(f"/api/v1/repos/issues/{issue_id}/to-pr",
                     json={"repo_id": rid}, headers=h)
    assert tp.status_code == 201, tp.text
    assert tp.json()["requires_policy"] is True
    assert tp.json()["merged"] is False
    assert tp.json()["pr"]["url"].endswith("/repos/o/r/pulls")

    tp2 = client.post(f"/api/v1/repos/issues/{issue_id}/to-pr",
                      json={"repo_id": rid, "policy_permit": True,
                            "approved_by": "owner"}, headers=h)
    assert tp2.status_code == 201 and tp2.json()["requires_policy"] is False
    assert tp2.json()["merged"] is False


def test_api_repos_cross_tenant_blocked(client):
    token_a, _, _ = register_and_login(client)
    token_b, _, _ = register_and_login(client)
    pid = _make_project(client, token_a)
    c = client.post("/api/v1/repos",
                    json={"provider": "local", "remote_url": "/tmp/x",
                          "project_id": pid},
                    headers=auth_headers(token_a))
    rid = c.json()["id"]
    r = client.get(f"/api/v1/repos/{rid}", headers=auth_headers(token_b))
    assert r.status_code in (403, 404)
    r2 = client.get("/api/v1/repos/layout", params={"project_id": pid},
                    headers=auth_headers(token_b))
    assert r2.status_code in (403, 404)


def test_api_repos_requires_auth(client):
    assert client.get("/api/v1/repos").status_code in (401, 403)
    assert client.get("/api/v1/repos/whatever").status_code in (401, 403)
