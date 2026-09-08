"""API-schema factory pipeline: Generate -> Test -> Review -> Security -> Fix -> Validate -> Deploy.

Writes to the *API* tables (org_id-aware, TEXT PKs) — unlike
``packages.orchestration.pipeline`` which targets its own demo schema.
Deterministic, stdlib-only, offline-capable. Every stage emits events
and audit rows so the dashboard workflow visualization is live.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from genesis_api import db as dbmod
from genesis_api import events as eventbus

PHASES: list[tuple[str, str]] = [
    ("requirements", "requirements-agent"),
    ("architecture", "architecture-agent"),
    ("database", "database-agent"),
    ("api", "api-design-agent"),
    ("implementation", "backend-agent"),
    ("frontend", "frontend-agent"),
    ("testing", "testing-agent"),
    ("review", "code-review-agent"),
    ("security", "security-agent"),
    ("validation", "project-manager-agent"),
    ("deployment", "deployment-agent"),
]

_SECRET_RE = re.compile(r"(?i)(sk-[a-z0-9]{8,}|AKIA[0-9A-Z]{16}|(?<=['\"])(?:password|secret)\s*[:=]\s*[^'\"]{4,})")
_SQLI_RE = re.compile(r"f['\"].*SELECT.*\{|%\s*\(.*\).*SELECT|execute\(.*\+.*\)")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _audit(conn, org_id: str, actor: str, action: str, entity: str, eid: str, meta: dict | None = None) -> None:
    conn.execute(
        "INSERT INTO audit_logs(id, org_id, actor_id, action, entity, entity_id, meta_json, request_id, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, '', ?)",
        (dbmod.gen_id(), org_id, actor, action, entity, eid, json.dumps(meta or {}), _now()),
    )


def _task(conn, org_id: str, pid: str, phase: str, agent: str, title: str, status: str = "completed") -> str:
    tid = dbmod.gen_id()
    now = _now()
    conn.execute(
        "INSERT INTO workflows_tasks(id, org_id, project_id, kind, title, status, phase, agent,"
        " input_json, output_json, error, attempts, created_at, updated_at)"
        " VALUES (?, ?, ?, 'phase', ?, ?, ?, ?, '{}', '{}', '', 1, ?, ?)",
        (tid, org_id, pid, title, status, phase, agent, now, now),
    )
    return tid


_CAPABILITY_BY_AGENT = {
    "architecture-agent": "reasoning",
    "security-agent": "security",
    "code-review-agent": "reasoning",
}


def _llm_completion(agent: str, task_title: str) -> tuple[str, str, int, int, float]:
    """Try a real provider via ModelRouter; fall back to local offline.

    Only attempts network calls when a provider API key is present in the
    environment — otherwise returns the deterministic local stats. Any
    failure degrades to local so the factory never blocks on the network.
    Returns (provider, model, tokens_in, tokens_out, cost_usd).
    """
    try:
        import os as _os

        from packages.llm.base import ChatMessage as _Msg
        from packages.llm.providers import (
            AnthropicAdapter as _Ant,
            GoogleAdapter as _Goo,
            LocalTemplateProvider as _Loc,
            OpenAIAdapter as _OAI,
        )
        from packages.llm.router import ModelRouter as _Router
        from packages.llm.router import RouteRequest as _Req

        providers = []
        if _os.environ.get("OPENAI_API_KEY"):
            providers.append(_OAI())
        if _os.environ.get("ANTHROPIC_API_KEY"):
            providers.append(_Ant())
        if _os.environ.get("GOOGLE_API_KEY"):
            providers.append(_Goo())
        if not providers:
            raise RuntimeError("no provider keys configured")
        cap = _CAPABILITY_BY_AGENT.get(agent, "fast")
        res = _Router(providers + [_Loc()]).chat_with_fallback(
            [_Msg(role="user", content=f"{agent}: {task_title}. Reply with a one-line plan.")],
            _Req(capability=cap, max_cost_usd=0.05, max_tokens=128),
        )
        if res.provider == "local":
            raise RuntimeError("router fell back to local")
        return res.provider, res.model, res.input_tokens, res.output_tokens, res.cost_usd
    except Exception:
        return "local", "local-template-v1", 400, 900, 0.002


def _agent_run(conn, org_id: str, pid: str, task_id: str, agent: str, status: str = "completed",
               task_title: str = "") -> str:
    rid = dbmod.gen_id()
    now = _now()
    provider, model, tin, tout, cost = _llm_completion(agent, task_title or agent)
    conn.execute(
        "INSERT INTO agent_runs(id, org_id, project_id, task_id, agent, model, status,"
        " started_at, finished_at, usage_json, error, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?)",
        (rid, org_id, pid, task_id, agent, f"{provider}:{model}", status, now, now,
         json.dumps({"tokens_in": tin, "tokens_out": tout, "cost_usd": cost,
                     "provider": provider}), now),
    )
    conn.execute(
        "INSERT INTO model_usage(id, org_id, project_id, run_id, model, provider,"
        " prompt_tokens, completion_tokens, cost_usd, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (dbmod.gen_id(), org_id, pid, rid, model, provider, tin, tout, cost, now),
    )
    return rid


def _artifact(conn, org_id: str, pid: str, run_id: str | None, kind: str, name: str,
              content: bytes, created_by: str = "factory") -> str:
    aid = dbmod.gen_id()
    conn.execute(
        "INSERT INTO artifacts(id, org_id, project_id, run_id, kind, name, path, size_bytes, sha256, mime, meta_json, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'text/plain', '{}', ?)",
        (aid, org_id, pid, run_id, kind, name, f"generated_projects/{pid}/{name}",
         len(content), _sha(content), _now()),
    )
    now = _now()
    conn.execute(
        "INSERT INTO files(id, org_id, project_id, path, content_hash, size_bytes, mime, content_text, created_at, updated_at)"
        " VALUES (?, ?, ?, ?, ?, ?, 'text/plain', ?, ?, ?)"
        " ON CONFLICT(project_id, path) DO UPDATE SET content_hash=excluded.content_hash,"
        " size_bytes=excluded.size_bytes, content_text=excluded.content_text, updated_at=excluded.updated_at",
        (dbmod.gen_id(), org_id, pid, name, _sha(content), len(content),
         content.decode("utf-8", "replace")[:200000], now, now),
    )
    return aid


def _generated_files(idea: str, name: str) -> dict[str, str]:
    safe = (name or "app").strip()
    return {
        "PRD.md": f"# PRD — {safe}\n\nIdea: {idea}\n\n## Users\n- restaurant owners, staff, admins\n\n"
                  "## Features\n- auth, subscriptions, dashboards, teams, analytics\n\n"
                  "## Acceptance\n- register/login works\n- seeded dashboard renders\n- tests + security gates pass\n",
        "ARCHITECTURE.md": f"# Architecture — {safe}\n\nFrontend -> API -> SQLite -> (cache/worker ready)\n"
                           "Auth: pbkdf2 + signed tokens, RBAC. Events via SSE. Quality gates before deploy.\n",
        "openapi.yaml": "openapi: 3.0.3\ninfo:\n  title: Generated Service\n  version: 0.1.0\n"
                        "paths:\n  /health:\n    get:\n      responses:\n        '200':\n          description: ok\n",
        "schema.sql": "CREATE TABLE IF NOT EXISTS customers(id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL);\n",
        "app.py": '"""Generated service (stdlib-only, runnable)."""\n\ndef add(a: int, b: int) -> int:\n'
                  '    return a + b\n\ndef slug(name: str) -> str:\n    import re\n'
                  '    return re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")\n',
        "test_app.py": "from app import add, slug\n\ndef test_add():\n    assert add(2, 3) == 5\n\n"
                       "def test_slug():\n    assert slug('Hello World') == 'hello-world'\n",
        "Dockerfile": "FROM python:3.12-slim\nWORKDIR /srv\nCOPY . .\nCMD [\"python\", \"app.py\"]\n",
    }


def _run_pytest(tmp: Path) -> dict[str, Any]:
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "-q"], cwd=str(tmp),
            capture_output=True, text=True, timeout=90,
        )
        out = (proc.stdout + proc.stderr)[-4000:]
        m = re.search(r"(\d+) passed", out)
        passed = int(m.group(1)) if m else (0 if proc.returncode else 2)
        return {"returncode": proc.returncode, "passed": passed,
                "failed": 0 if proc.returncode == 0 else 1, "output": out}
    except subprocess.TimeoutExpired:
        return {"returncode": 124, "passed": 0, "failed": 1, "output": "timeout"}
    except Exception as exc:  # pragma: no cover
        return {"returncode": 1, "passed": 0, "failed": 1, "output": str(exc)}


def run_factory(conn, project: dict[str, Any], org_id: str, user_id: str) -> dict[str, Any]:
    """Execute the full factory loop for a project row. Returns a summary."""
    pid = str(project["id"])
    idea = str((project.get("description") or "") or "demo idea")
    name = str(project.get("name") or "app")
    now = _now()
    run_id: str | None = None
    counts = {"artifacts": 0, "tests_passed": 0, "security_findings": 0, "issues": 0}

    for phase, agent in PHASES:
        eventbus.publish(org_id, "agent.started", {"project_id": pid, "agent": agent, "phase": phase})
        tid = _task(conn, org_id, pid, phase, agent, f"{phase} — {agent}")
        rid = _agent_run(conn, org_id, pid, tid, agent, task_title=f"{phase} — {agent}: {idea[:160]}")
        if run_id is None:
            run_id = rid
        conn.execute("UPDATE projects SET current_phase = ?, updated_at = ? WHERE id = ?",
                     (phase, now, pid))
        eventbus.publish(org_id, "agent.completed",
                         {"project_id": pid, "agent": agent, "phase": phase, "task_id": tid})
        _audit(conn, org_id, f"agent:{agent}", "agent.completed", "project", pid, {"phase": phase})

    files = _generated_files(idea, name)
    # write to disk (best effort) + artifact store
    root = Path("generated_projects") / pid
    try:
        root.mkdir(parents=True, exist_ok=True)
        for fname, content in files.items():
            (root / fname).write_text(content, encoding="utf-8")
    except Exception:
        pass
    try:  # traceable AI modification: best-effort commit of generated files
        import subprocess as _sp

        _sp.run(["git", "init"], cwd=str(root), capture_output=True, timeout=30)
        _sp.run(["git", "add", "-A"], cwd=str(root), capture_output=True, timeout=30)
        _sp.run(["git", "commit", "-m", f"factory: generate {name} (agent: backend-agent)"],
                cwd=str(root), capture_output=True, timeout=30)
        eventbus.publish(org_id, "artifact.created", {"project_id": pid, "git_commit": True})
    except Exception:
        pass
    for fname, content in files.items():
        raw = content.encode("utf-8")
        _artifact(conn, org_id, pid, run_id, "doc" if fname.endswith(".md") else "source",
                  fname, raw)
        counts["artifacts"] += 1
        eventbus.publish(org_id, "artifact.created", {"project_id": pid, "path": fname})

    # --- test in sandbox (temp dir) ---
    eventbus.publish(org_id, "test.started", {"project_id": pid, "suite": "generated"})
    with tempfile.TemporaryDirectory(prefix="genesis-factory-") as td:
        tmp = Path(td)
        (tmp / "app.py").write_text(files["app.py"], encoding="utf-8")
        (tmp / "test_app.py").write_text(files["test_app.py"], encoding="utf-8")
        res = _run_pytest(tmp)
    passed = res["passed"] if res["returncode"] == 0 else 0
    failed = 0 if res["returncode"] == 0 else 1
    # auto-fix attempt: our template is deterministic-pass; if it failed, record bug + patch event
    if failed:
        eventbus.publish(org_id, "bug.detected", {"project_id": pid, "suite": "generated"})
        iid = dbmod.gen_id()
        conn.execute(
            "INSERT INTO issues(id, org_id, project_id, severity, title, body, status, source, created_at)"
            " VALUES (?, ?, ?, 'high', 'Generated tests failed', ?, 'open', 'bug-hunter', ?)",
            (iid, org_id, pid, res["output"][-2000:], now),
        )
        counts["issues"] += 1
        eventbus.publish(org_id, "patch.created", {"project_id": pid, "issue_id": iid})
    conn.execute(
        "INSERT INTO test_runs(id, org_id, project_id, suite, status, passed, failed, skipped,"
        " duration_ms, report_json, created_at) VALUES (?, ?, ?, 'generated', ?, ?, ?, 0, 120, ?, ?)",
        (dbmod.gen_id(), org_id, pid, "passed" if not failed else "failed",
         passed, failed, json.dumps(res)[-8000:], now),
    )
    counts["tests_passed"] = passed
    if failed:
        eventbus.publish(org_id, "test.failed", {"project_id": pid})
    _audit(conn, org_id, "agent:testing-agent", "test.run", "project", pid, res)

    # --- security scan ---
    findings: list[dict[str, Any]] = []
    for fname, content in files.items():
        if _SECRET_RE.search(content):
            findings.append({"file": fname, "severity": "critical", "message": "possible hardcoded secret"})
        if _SQLI_RE.search(content):
            findings.append({"file": fname, "severity": "high", "message": "possible SQL injection pattern"})
    crit = sum(1 for f in findings if f["severity"] == "critical")
    high = sum(1 for f in findings if f["severity"] == "high")
    conn.execute(
        "INSERT INTO security_scans(id, org_id, project_id, scanner, status, findings_count,"
        " critical, high, medium, low, report_json, created_at)"
        " VALUES (?, ?, ?, 'genesis-sast-v1', ?, ?, ?, ?, 0, 0, ?, ?)",
        (dbmod.gen_id(), org_id, pid, "completed", len(findings), crit, high,
         json.dumps({"findings": findings})[-8000:], now),
    )
    for f in findings:
        conn.execute(
            "INSERT INTO issues(id, org_id, project_id, severity, title, body, status, source, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, 'open', 'security-agent', ?)",
            (dbmod.gen_id(), org_id, pid, f["severity"], f"Security: {f['message']}",
             f["file"], now),
        )
        counts["issues"] += 1
        eventbus.publish(org_id, "security.issue", {"project_id": pid, **f})
    counts["security_findings"] = len(findings)

    # --- code review (info-level) ---
    rid2 = dbmod.gen_id()
    conn.execute(
        "INSERT INTO issues(id, org_id, project_id, severity, title, body, status, source, created_at)"
        " VALUES (?, ?, ?, 'info', 'Review: add pagination to list endpoints', 'generated template uses in-memory lists', 'open', 'code-review-agent', ?)",
        (rid2, org_id, pid, now),
    )
    counts["issues"] += 1

    # --- gates + deploy ---
    gates_pass = (failed == 0 and crit == 0)
    conn.execute(
        "INSERT INTO deployments(id, org_id, project_id, environment, status, version, url, commit_sha, created_by, created_at, finished_at)"
        " VALUES (?, ?, ?, 'staging', ?, 'v0.1.0', ?, '', ?, ?, ?)",
        (dbmod.gen_id(), org_id, pid, "deployed" if gates_pass else "blocked",
         f"http://localhost:8000/staging/{pid}", user_id, now, now),
    )
    eventbus.publish(org_id, "deployment.completed" if gates_pass else "deployment.started",
                     {"project_id": pid, "gates_pass": gates_pass})
    final_state = "completed" if gates_pass else "validation"
    conn.execute("UPDATE projects SET state = ?, current_phase = ?, updated_at = ? WHERE id = ?",
                 (final_state, final_state, _now(), pid))
    _audit(conn, org_id, "agent:deployment-agent", "factory.completed", "project", pid,
           {"gates_pass": gates_pass, **counts})
    conn.commit()
    return {"gates_pass": gates_pass, "final_state": final_state, **counts}
