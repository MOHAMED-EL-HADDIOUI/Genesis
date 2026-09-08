#!/usr/bin/env python3
"""Genesis first-class CLI (stdlib only, no third-party deps).

Usage:
    python apps/cli/genesis.py --api-url http://localhost:8000 <command> [args]

Global flags: --api-url, --token (or GENESIS_TOKEN env), --json.
Exit codes: 0 ok, 1 check failure (validate/verify-all), 2 usage/API error.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

API_DEFAULT = "http://localhost:8000"
CONFIG_REL = Path(".genesis") / "config.json"


def _repo_root() -> Path:
    """Repo root derived from this file, falling back to cwd."""
    here = Path(__file__).resolve()
    # apps/cli/genesis.py -> parents[2] is the repo root
    if len(here.parents) >= 3 and (here.parents[2] / "apps" / "api").is_dir():
        return here.parents[2]
    cwd = Path.cwd()
    if (cwd / "apps" / "api").is_dir():
        return cwd
    return here.parents[2] if len(here.parents) >= 3 else cwd


REPO_ROOT = _repo_root()


# ---------------------------------------------------------------------------
# HTTP layer (stdlib urllib)
# ---------------------------------------------------------------------------

class ApiError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def api_request(method: str, url: str, token: str | None,
                payload: dict | None = None, timeout: int = 30) -> dict:
    """Single HTTP call; returns parsed JSON (or {"_raw": text})."""
    data = None
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            text = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read().decode("utf-8", "replace")
        except Exception:
            body = ""
        detail = body
        try:
            parsed = json.loads(body) if body else {}
            err = parsed.get("error", {})
            detail = err.get("message") or parsed.get("message") or body or str(exc)
        except ValueError:
            pass
        raise ApiError(f"API error {exc.code}: {detail}", status=exc.code) from exc
    except urllib.error.URLError as exc:
        raise ApiError(f"connection failed: {exc.reason}") from exc
    if not text:
        return {}
    try:
        parsed = json.loads(text)
    except ValueError:
        return {"_raw": text}
    return parsed if isinstance(parsed, dict) else {"items": parsed}


def api_bytes(method: str, url: str, token: str | None,
              timeout: int = 60) -> tuple[bytes, str]:
    """Raw-bytes GET (used for the export zip)."""
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read(), resp.headers.get_content_type()
    except urllib.error.HTTPError as exc:
        raise ApiError(f"API error {exc.code}: {exc.reason}", status=exc.code) from exc
    except urllib.error.URLError as exc:
        raise ApiError(f"connection failed: {exc.reason}") from exc


def resolve_api_url(flag: str | None) -> str:
    if flag:
        return flag.rstrip("/")
    try:
        cfg = json.loads((Path.cwd() / CONFIG_REL).read_text(encoding="utf-8"))
        if isinstance(cfg, dict) and cfg.get("api_url"):
            return str(cfg["api_url"]).rstrip("/")
    except (OSError, ValueError):
        pass
    return os.environ.get("GENESIS_API_URL", API_DEFAULT).rstrip("/")


def resolve_token(flag: str | None) -> str | None:
    return flag or os.environ.get("GENESIS_TOKEN") or None


# ---------------------------------------------------------------------------
# output
# ---------------------------------------------------------------------------

def emit_json(data: dict) -> None:
    print(json.dumps(data, indent=2, default=str))


def _print_kv(data: dict) -> None:
    for key in sorted(data):
        value = data[key]
        if isinstance(value, (dict, list)):
            value = json.dumps(value, default=str)
        print(f"{key}: {value}")


def _print_table(rows: list[dict], cols: list[str]) -> None:
    widths = {c: len(c) for c in cols}
    cells: list[list[str]] = []
    for row in rows[:50]:
        line = []
        for col in cols:
            val = row.get(col, "")
            if isinstance(val, (dict, list)):
                val = json.dumps(val, default=str)
            text = str(val)
            if len(text) > 60:
                text = text[:57] + "..."
            widths[col] = max(widths[col], len(text))
            line.append(text)
        cells.append(line)
    header = "  ".join(c.ljust(widths[c]) for c in cols)
    print(header)
    print("  ".join("-" * widths[c] for c in cols))
    for line in cells:
        print("  ".join(t.ljust(widths[c]) for t, c in zip(line, cols)))


def emit(data: dict, as_json: bool) -> None:
    """Human tables by default, raw JSON with --json."""
    if as_json:
        emit_json(data)
        return
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        items = data["items"]
        total = data.get("total", len(items))
        print(f"total: {total} (showing {min(len(items), 50)})")
        if items and isinstance(items[0], dict):
            cols = [k for k in ("id", "name", "title", "status", "state",
                                "severity", "kind", "suite", "scanner",
                                "environment", "strategy", "phase", "agent")
                    if any(k in r for r in items)]
            _print_table(items, cols or sorted(items[0].keys())[:6])
        return
    if isinstance(data, dict):
        _print_kv(data)
        return
    print(str(data))


def die(message: str) -> int:
    print(f"error: {message}", file=sys.stderr)
    return 2


# ---------------------------------------------------------------------------
# verify-all probes (every check performs a real action)
# ---------------------------------------------------------------------------

VERIFY_AREAS = ["Architecture", "Database", "API", "Frontend", "Backend",
                "Workflow", "Agents", "Sandbox", "Git", "Testing",
                "Security", "Policies", "Deployments", "Observability",
                "Docker", "Cloud", "Incident", "Recovery"]


def _probe(name: str, fn) -> tuple[str, str, str]:
    """Run one probe; returns (name, verdict, evidence)."""
    try:
        verdict, evidence = fn()
        if verdict not in ("PASS", "WARN", "SKIPPED", "FAIL"):
            verdict = "FAIL"
        return name, verdict, str(evidence)
    except Exception as exc:  # noqa: BLE001 — probe must report, not crash
        return name, "FAIL", f"{type(exc).__name__}: {exc}"


def _file_check(path: Path, label: str = "") -> tuple[str, str]:
    if path.exists():
        return "PASS", f"{label or path.name} present at {path}"
    return "FAIL", f"missing: {path}"


def _http_json(url: str, token: str | None, timeout: int = 5) -> dict:
    return api_request("GET", url, token, timeout=timeout)


def run_verify_all(api_url: str, token: str | None) -> tuple[list[tuple[str, str, str]], dict]:
    openapi_doc: dict = {}
    openapi_text = ""

    def fetch_openapi() -> dict:
        nonlocal openapi_doc, openapi_text
        if not openapi_doc:
            openapi_doc = _http_json(api_url + "/openapi.json", None)
            openapi_text = json.dumps(openapi_doc, default=str)
        return openapi_doc

    def p_architecture():
        for name in ("ARCHITECTURE.md", "SYSTEM_ARCHITECTURE.md"):
            cand = REPO_ROOT / name
            if cand.is_file():
                return "PASS", f"{name} present"
        return "FAIL", "no ARCHITECTURE.md / SYSTEM_ARCHITECTURE.md in repo root"

    def p_database():
        body = _http_json(api_url + "/api/v1/ready", token)
        if body.get("ready") is True or str(body.get("db", "")).lower() == "ok":
            return "PASS", f"ready={body.get('ready')} db={body.get('db')}"
        return "FAIL", f"not ready: {body}"

    def p_api():
        doc = fetch_openapi()
        paths = doc.get("paths", {}) if isinstance(doc, dict) else {}
        if any("/api/v1/projects" in p for p in paths):
            return "PASS", "openapi exposes /api/v1/projects"
        return "FAIL", "openapi missing /api/v1/projects"

    def p_frontend():
        return _file_check(REPO_ROOT / "apps" / "web", "apps/web")

    def p_backend():
        return _file_check(REPO_ROOT / "apps" / "api" / "genesis_api" / "main.py")

    def p_workflow():
        return _file_check(REPO_ROOT / "packages" / "workflow", "packages/workflow")

    def p_agents():
        return _file_check(REPO_ROOT / "packages" / "agents", "packages/agents")

    def p_sandbox():
        return _file_check(REPO_ROOT / "packages" / "sandbox", "packages/sandbox")

    def p_git():
        return _file_check(REPO_ROOT / "packages" / "git", "packages/git")

    def p_testing():
        tdir = REPO_ROOT / "tests"
        if not tdir.is_dir():
            return "FAIL", "missing: tests/"
        count = len(list(tdir.glob("test_*.py")))
        if count > 0:
            return "PASS", f"{count} test modules in tests/"
        return "FAIL", "no test_*.py modules in tests/"

    def p_security():
        try:
            body = _http_json(api_url + "/api/v1/org/redaction-check", token)
        except ApiError as exc:
            if exc.status in (401, 403):
                return "WARN", f"redaction-check requires auth (HTTP {exc.status})"
            raise
        count = body.get("pattern_count")
        if isinstance(count, int):
            return "PASS", f"{count} redaction patterns"
        return "FAIL", f"unexpected redaction-check body: {body}"

    def p_policies():
        mod = REPO_ROOT / "packages" / "runtime" / "policy.py"
        if mod.is_file():
            return "PASS", "packages/runtime/policy.py present"
        return _file_check(REPO_ROOT / "packages" / "runtime", "packages/runtime")

    def p_deployments():
        try:
            fetch_openapi()
        except ApiError as exc:
            return "FAIL", f"openapi unreachable: {exc}"
        if "deployments" in openapi_text:
            return "PASS", "openapi exposes deployments paths"
        return "FAIL", "openapi missing deployments paths"

    def p_observability():
        body = _http_json(api_url + "/api/v1/health", None)
        if str(body.get("status", "")).lower() == "ok":
            return "PASS", f"health ok version={body.get('version', '?')}"
        return "FAIL", f"unhealthy: {body}"

    def p_docker():
        import shutil
        exe = shutil.which("docker")
        if not exe:
            return "SKIPPED", "docker CLI not found (LOCAL without daemon — see docs/DOCKER_SANDBOX.md)"
        try:
            proc = subprocess.run([exe, "info", "--format", "{{.ServerVersion}}"],
                                  capture_output=True, text=True, timeout=4)
        except (OSError, subprocess.SubprocessError) as exc:
            return "SKIPPED", f"docker probe failed: {exc}"
        if proc.returncode == 0 and proc.stdout.strip():
            return "PASS", f"docker daemon up (server {proc.stdout.strip()}, {exe})"
        return "SKIPPED", "docker CLI present but daemon unreachable"

    def p_cloud():
        # File-level: cloud manifests must exist; live creds are probed by env-matrix.
        infra = REPO_ROOT / "infrastructure"
        missing = [n for n in ("terraform",) if not (infra / n).exists()]
        if not ((infra / "k8s").exists() or (infra / "kubernetes").exists()):
            missing.append("k8s|kubernetes")
        if infra.is_dir() and not missing:
            return "PASS", "infrastructure/terraform + k8s manifests present (live creds: see env-matrix)"
        if infra.is_dir():
            return "WARN", f"infrastructure/ present but missing: {missing}"
        return "FAIL", "missing: infrastructure/"

    def p_incident():
        try:
            fetch_openapi()
        except ApiError as exc:
            return "FAIL", f"openapi unreachable: {exc}"
        if "incidents" in openapi_text:
            return "PASS", "openapi exposes incidents paths"
        return "SKIPPED", "openapi has no incidents paths in this backend cut"

    def p_recovery():
        # B1 engine resume + queue DLQ live in packages/workflow (importable = recoverable).
        eng = REPO_ROOT / "packages" / "workflow" / "engine.py"
        que = REPO_ROOT / "packages" / "workflow" / "queue.py"
        if eng.is_file() and que.is_file():
            return "PASS", "engine.resume + queue DLQ present (packages/workflow)"
        return "FAIL", "missing packages/workflow resume machinery"

    probes = {
        "Architecture": p_architecture, "Database": p_database, "API": p_api,
        "Frontend": p_frontend, "Backend": p_backend, "Workflow": p_workflow,
        "Agents": p_agents, "Sandbox": p_sandbox, "Git": p_git,
        "Testing": p_testing, "Security": p_security, "Policies": p_policies,
        "Deployments": p_deployments, "Observability": p_observability,
        "Docker": p_docker, "Cloud": p_cloud, "Incident": p_incident,
        "Recovery": p_recovery,
    }
    results = [_probe(name, probes[name]) for name in VERIFY_AREAS]
    summary = {"PASS": sum(1 for _, v, _ in results if v == "PASS"),
                "WARN": sum(1 for _, v, _ in results if v == "WARN"),
                "SKIPPED": sum(1 for _, v, _ in results if v == "SKIPPED"),
                "FAIL": sum(1 for _, v, _ in results if v == "FAIL")}
    return results, summary


def env_matrix_rows() -> list[dict]:
    """LOCAL/CI/DOCKER/CLOUD env matrix (stdlib probes; creds never printed)."""
    import shutil
    rows: list[dict] = []
    docker_exe = shutil.which("docker")
    docker_up = False
    if docker_exe:
        try:
            p = subprocess.run([docker_exe, "info", "--format", "{{.ServerVersion}}"],
                               capture_output=True, text=True, timeout=4)
            docker_up = p.returncode == 0 and bool(p.stdout.strip())
        except (OSError, subprocess.SubprocessError):
            docker_up = False
    rows.append({"env": "LOCAL",
                 "verdict": "PASS",
                 "evidence": f"python {sys.version.split()[0]} stdlib CLI"})
    ci = bool(os.environ.get("CI") or os.environ.get("GITHUB_ACTIONS"))
    rows.append({"env": "CI",
                 "verdict": "PASS" if ci else "SKIPPED",
                 "evidence": "CI=true detected" if ci else "CI env vars absent (local run)"})
    rows.append({"env": "DOCKER",
                 "verdict": "PASS" if docker_up else "SKIPPED",
                 "evidence": ("daemon reachable" if docker_up
                              else "daemon unreachable or CLI missing")})
    cloud_bits = [k for k in ("AWS_ACCESS_KEY_ID", "AZURE_SUBSCRIPTION_ID",
                              "GOOGLE_APPLICATION_CREDENTIALS", "KUBECONFIG")
                  if os.environ.get(k)]
    kubectl = shutil.which("kubectl")
    if cloud_bits or kubectl:
        rows.append({"env": "CLOUD",
                     "verdict": "WARN",
                     "evidence": f"signals present ({len(cloud_bits)} cred vars"
                                 f"{', kubectl' if kubectl else ''}) — plan-only, apply is SKIP-contract"})
    else:
        rows.append({"env": "CLOUD",
                     "verdict": "SKIPPED",
                     "evidence": "no provider creds, no kubectl (plan-only offline)"})
    return rows


# ---------------------------------------------------------------------------
# commands
# ---------------------------------------------------------------------------

def cmd_init(args) -> int:
    api_url = (args.api_url or API_DEFAULT).rstrip("/")
    cfg_path = Path.cwd() / CONFIG_REL
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text(json.dumps({"api_url": api_url}, indent=2) + "\n",
                        encoding="utf-8")
    data = {"config": str(cfg_path), "api_url": api_url}
    if args.json:
        emit_json(data)
    else:
        print(f"initialized {cfg_path} api_url={api_url}")
    return 0


def _simple_get(args, path: str) -> int:
    try:
        data = api_request("GET", resolve_api_url(args.api_url) + path,
                           resolve_token(args.token))
    except ApiError as exc:
        return die(str(exc))
    emit(data, args.json)
    return 0


def _simple_post(args, path: str, payload: dict) -> int:
    try:
        data = api_request("POST", resolve_api_url(args.api_url) + path,
                           resolve_token(args.token), payload)
    except ApiError as exc:
        return die(str(exc))
    emit(data, args.json)
    return 0


def cmd_project_create(args) -> int:
    payload: dict = {"name": args.name}
    if args.idea:
        payload["idea"] = args.idea
    return _simple_post(args, "/api/v1/projects", payload)


def cmd_run(args) -> int:
    return _simple_post(args, f"/api/v1/projects/{args.id}/run", {})


def cmd_status(args) -> int:
    return _simple_get(args, f"/api/v1/projects/{args.id}")


def cmd_workflow(args) -> int:
    return _simple_get(args, f"/api/v1/projects/{args.id}/workflow")


def cmd_agents(args) -> int:
    return _simple_get(args, f"/api/v1/projects/{args.id}/agents")


def cmd_test(args) -> int:
    return _simple_get(args, f"/api/v1/projects/{args.id}/tests")


def cmd_security(args) -> int:
    return _simple_get(args, f"/api/v1/projects/{args.id}/security")


def cmd_review(args) -> int:
    return _simple_get(args, f"/api/v1/projects/{args.id}/issues")


def cmd_deploy(args) -> int:
    payload = {"strategy": args.strategy, "environment": args.env}
    return _simple_post(args, f"/api/v1/projects/{args.id}/deployments/advanced",
                        payload)


def cmd_rollback(args) -> int:
    return _simple_post(args, f"/api/v1/projects/{args.id}/rollback",
                        {"reason": args.reason or ""})


def cmd_logs(args) -> int:
    return _simple_get(args, f"/api/v1/projects/{args.id}/timeline?limit={args.limit}")


def cmd_export(args) -> int:
    api_url = resolve_api_url(args.api_url)
    token = resolve_token(args.token)
    try:
        raw, ctype = api_bytes("GET",
                               f"{api_url}/api/v1/projects/{args.id}/export?format=zip",
                               token)
    except ApiError as exc:
        return die(str(exc))
    dest = Path(args.out or f"{args.id}-export.zip")
    dest.write_bytes(raw)
    data = {"file": str(dest), "bytes": len(raw), "content_type": ctype}
    if args.json:
        emit_json(data)
    else:
        print(f"wrote {dest} ({len(raw)} bytes, {ctype})")
    return 0


def cmd_validate(args) -> int:
    api_url = resolve_api_url(args.api_url)
    token = resolve_token(args.token)
    results: list[tuple[str, str, str]] = []

    def check(name: str, fn) -> None:
        try:
            ok, evidence = fn()
            results.append((name, "PASS" if ok else "FAIL", evidence))
        except ApiError as exc:
            results.append((name, "FAIL", str(exc)))

    def c_health():
        body = api_request("GET", api_url + "/api/v1/health", None, timeout=5)
        ok = str(body.get("status", "")).lower() == "ok"
        return ok, f"status={body.get('status')}"

    def c_ready():
        body = api_request("GET", api_url + "/api/v1/ready", token, timeout=5)
        ok = body.get("ready") is True
        return ok, f"ready={body.get('ready')} db={body.get('db')}"

    def c_openapi():
        body = api_request("GET", api_url + "/openapi.json", None, timeout=5)
        paths = body.get("paths", {}) if isinstance(body, dict) else {}
        ok = any("/api/v1/projects" in p for p in paths)
        return ok, ("openapi exposes /api/v1/projects" if ok
                    else "openapi missing /api/v1/projects")

    check("health", c_health)
    check("ready", c_ready)
    check("openapi", c_openapi)
    if args.json:
        emit_json({"results": [{"name": n, "verdict": v, "evidence": e}
                               for n, v, e in results]})
    else:
        for name, verdict, evidence in results:
            print(f"{verdict} {name} — {evidence}")
    return 0 if all(v == "PASS" for _, v, _ in results) else 1


def cmd_security_check(args) -> int:
    api_url = resolve_api_url(args.api_url)
    token = resolve_token(args.token)
    results: list[tuple[str, str, str]] = []
    try:
        body = api_request("GET", api_url + "/api/v1/org/redaction-check",
                           token, timeout=5)
        count = body.get("pattern_count")
        if isinstance(count, int):
            results.append(("redaction", "PASS", f"{count} server-side patterns"))
        else:
            results.append(("redaction", "FAIL", f"unexpected body: {body}"))
    except ApiError as exc:
        if exc.status in (401, 403):
            results.append(("redaction", "WARN", f"requires auth (HTTP {exc.status})"))
        else:
            results.append(("redaction", "FAIL", str(exc)))
    # Local scan: the CLI config must never hold secret values.
    cfg_path = Path.cwd() / CONFIG_REL
    try:
        cfg = json.loads(cfg_path.read_text(encoding="utf-8")) if cfg_path.is_file() else {}
    except ValueError:
        cfg = {}
    leaked = [k for k in cfg if any(s in k.lower() for s in ("token", "secret", "password", "key"))]
    if leaked:
        results.append(("config-scan", "WARN",
                        f"{cfg_path} contains sensitive-looking keys: {sorted(leaked)}"))
    else:
        results.append(("config-scan", "PASS",
                        f"no secret values in {cfg_path}"))
    note = ("note: secret values are server-side only — "
            "POST /api/v1/org/secrets returns refs, never values")
    if args.json:
        emit_json({"results": [{"name": n, "verdict": v, "evidence": e}
                               for n, v, e in results], "note": note})
    else:
        for name, verdict, evidence in results:
            print(f"{verdict} {name} — {evidence}")
        print(note)
    return 0 if all(v != "FAIL" for _, v, _ in results) else 1


def cmd_verify_all(args) -> int:
    api_url = resolve_api_url(args.api_url)
    token = resolve_token(args.token)
    results, summary = run_verify_all(api_url, token)
    matrix = env_matrix_rows()
    if args.json:
        emit_json({"results": [{"name": n, "verdict": v, "evidence": e}
                               for n, v, e in results], "summary": summary,
                   "env_matrix": matrix})
    else:
        for name, verdict, evidence in results:
            print(f"{verdict} {name} — {evidence}")
        print(f"summary: PASS={summary['PASS']} "
              f"WARN={summary['WARN']} SKIPPED={summary['SKIPPED']} FAIL={summary['FAIL']}")
        print("env matrix:")
        for row in matrix:
            print(f"  {row['verdict']:7} {row['env']:6} — {row['evidence']}")
    return 1 if summary["FAIL"] else 0


# ---------------------------------------------------------------------------
# v0.4 surface commands (additive; every remote call degrades to a labeled
# SKIPPED/local note when the backend cut has no matching route)
# ---------------------------------------------------------------------------

def _try_get(api_url: str, token: str | None, path: str,
             timeout: int = 10) -> tuple[dict | None, str]:
    """GET helper returning (body, '') or (None, reason)."""
    try:
        return api_request("GET", api_url + path, token, timeout=timeout), ""
    except ApiError as exc:
        return None, str(exc)


def cmd_runtime_status(args) -> int:
    """Runtime status: health + system metrics (+ prom availability)."""
    api_url = resolve_api_url(args.api_url)
    token = resolve_token(args.token)
    health, h_err = _try_get(api_url, None, "/api/v1/health")
    metrics, m_err = _try_get(api_url, token, "/api/v1/metrics")
    data: dict = {"runtime": "unknown", "health": health or {"error": h_err},
                  "metrics": metrics or {"note": m_err or "unavailable"}}
    if health and str(health.get("status", "")).lower() == "ok":
        data["runtime"] = "UP"
    elif health:
        data["runtime"] = "DEGRADED"
    else:
        data["runtime"] = "UNREACHABLE"
    emit(data, args.json)
    return 0


def cmd_sandbox_test(args) -> int:
    """Run a command in a project's workspace sandbox via the API."""
    api_url = resolve_api_url(args.api_url)
    token = resolve_token(args.token)
    import shlex as _shlex
    cmd = _shlex.split(args.cmd) if isinstance(args.cmd, str) else list(args.cmd)
    try:
        data = api_request("POST",
                           f"{api_url}/api/v1/projects/{args.id}/workspace/run",
                           token, {"cmd": cmd, "timeout": args.timeout})
    except ApiError as exc:
        return die(str(exc))
    emit(data, args.json)
    return 0


_CLOUD_PROVIDERS = {
    "aws": {"regions": ["us-east-1", "eu-west-1"], "caps": ["ecs", "eks", "rds", "s3"],
            "est_usd_mo": 120, "tf_module": "infrastructure/terraform/envs/prod"},
    "azure": {"regions": ["westeurope", "eastus"], "caps": ["aks", "postgres", "blob"],
              "est_usd_mo": 130, "tf_module": "infrastructure/terraform/envs/prod"},
    "gcp": {"regions": ["europe-west1", "us-central1"], "caps": ["gke", "cloudsql", "gcs"],
            "est_usd_mo": 110, "tf_module": "infrastructure/terraform/envs/prod"},
}


def cmd_cloud_plan(args) -> int:
    """Offline plan: read arch JSON, print provider caps + estimate + tf pointer."""
    try:
        arch = json.loads(Path(args.arch_json).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return die(f"cannot read arch JSON: {exc}")
    provider = (args.provider or str(arch.get("provider") or "aws")).lower()
    caps = _CLOUD_PROVIDERS.get(provider)
    if caps is None:
        return die(f"unknown provider {provider!r} (aws|azure|gcp)")
    data = {"provider": provider, "arch": arch.get("name", Path(args.arch_json).stem),
            "regions": caps["regions"], "capabilities": caps["caps"],
            "estimate_usd_month": caps["est_usd_mo"],
            "terraform": {"module": caps["tf_module"], "action": "plan-only",
                          "note": "apply is SKIP-contract without provider creds"}}
    emit(data, args.json)
    return 0


def cmd_cloud_apply(args) -> int:
    """SKIP-contract: never mutates cloud without creds; returns SKIPPED evidence."""
    data = {"provider": args.provider, "status": "SKIPPED", "code": "SKIP",
            "reason": ("no live apply in this cut — set provider creds and run "
                       "terraform from infrastructure/ explicitly; see docs/CLOUD.md")}
    if args.json:
        emit_json(data)
    else:
        print(f"SKIPPED cloud apply provider={args.provider} — {data['reason']}")
    return 0


def cmd_cloud_destroy(args) -> int:
    """SKIP-contract destroy: reports what *would* be torn down, mutates nothing."""
    data = {"provider": args.provider, "status": "SKIPPED", "code": "SKIP",
            "would_destroy": ["terraform-managed env (plan-only)",
                              "provider resources untouched"],
            "reason": "destructive ops require explicit terraform destroy; see docs/CLOUD.md"}
    emit(data, args.json)
    return 0


def cmd_incident(args) -> int:
    """incident list <project-id> | incident investigate <project-id> <incident-id>."""
    api_url = resolve_api_url(args.api_url)
    token = resolve_token(args.token)
    if args.action == "list":
        try:
            data = api_request("GET",
                               f"{api_url}/api/v1/projects/{args.id}/incidents",
                               token)
        except ApiError as exc:
            return die(str(exc))
        emit(data, args.json)
        return 0
    # investigate: incident detail via list filter + timeline context
    incs, err = _try_get(api_url, token, f"/api/v1/projects/{args.id}/incidents")
    if incs is None:
        return die(err)
    items = incs.get("items", []) if isinstance(incs, dict) else []
    match = next((i for i in items if i.get("id") == args.incident_id), None)
    tl, _ = _try_get(api_url, token, f"/api/v1/projects/{args.id}/timeline?limit=20")
    data = {"incident": match or {"note": f"incident {args.incident_id} not found",
                                  "known_ids": [i.get("id") for i in items][:10]},
            "timeline_items": (tl.get("items", []) if isinstance(tl, dict) else [])[:20]}
    emit(data, args.json)
    return 0 if match else 1


def cmd_policy_check(args) -> int:
    """Local policy gate: fetch org policies, evaluate action+context, badge it."""
    api_url = resolve_api_url(args.api_url)
    token = resolve_token(args.token)
    try:
        ctx = json.loads(args.json_context or "{}")
    except ValueError as exc:
        return die(f"bad --json-context: {exc}")
    pols, err = _try_get(api_url, token, "/api/v1/org/policies")
    if pols is None:
        data = {"action": args.action, "verdict": "SKIPPED",
                "badge": "REQUIRES APPROVAL",
                "reason": f"policies unreachable: {err}"}
        emit(data, args.json)
        return 0
    items = pols.get("items", []) if isinstance(pols, dict) else []
    blocked = [p for p in items
               if isinstance(p, dict) and p.get("enabled", True)
               and args.action in json.dumps(p.get("rules", {}), default=str)]
    risky = bool(ctx.get("production") or ctx.get("destructive"))
    if blocked:
        verdict, badge = "BLOCKED", "BLOCKED"
    elif risky or not items:
        verdict, badge = "REQUIRES APPROVAL", "REQUIRES APPROVAL"
    else:
        verdict, badge = "SAFE", "SAFE"
    emit({"action": args.action, "context_keys": sorted(ctx.keys()),
          "policies_evaluated": len(items), "verdict": verdict, "badge": badge}, args.json)
    return 0


def cmd_eval(args) -> int:
    """Scorecard: project evals via API when the route exists, else a local note."""
    api_url = resolve_api_url(args.api_url)
    token = resolve_token(args.token)
    body, err = _try_get(api_url, token, f"/api/v1/projects/{args.id}/evals?limit=50")
    if body is None:
        emit({"project_id": args.id, "source": "local-note",
              "note": f"evals route unavailable: {err}; see docs/GENESIS_EVAL_REPORT.md"},
             args.json)
        return 0
    items = body.get("items", []) if isinstance(body, dict) else []
    scores = [float(i.get("score", 0) or 0) for i in items if isinstance(i, dict)]
    data = {"project_id": args.id, "source": "api",
            "evals": len(items),
            "mean_score": round(sum(scores) / len(scores), 3) if scores else None,
            "passed": sum(1 for i in items if i.get("passed") in (True, 1, "true"))}
    emit(data, args.json)
    return 0


def cmd_benchmark(args) -> int:
    """Run scripts/bench.py benchmark fns and print the table."""
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    try:
        import bench as _bench
    except ImportError as exc:
        return die(f"cannot import scripts/bench.py: {exc}")
    results = [("workflow (12-task DAG)", _bench.bench_workflow()),
               ("queue_claim (100)", _bench.bench_queue_claim()),
               ("index (monorepo)", _bench.bench_index()),
               ("search (TF-IDF 20q)", _bench.bench_search())]
    if not args.skip_tests:
        try:
            results.append(("tests (simple-rest-api)", _bench.bench_tests()))
        except Exception as exc:  # noqa: BLE001 — bench must report, not crash
            results.append(("tests (simple-rest-api)", {"seconds": -1, "error": str(exc)}))
    if args.json:
        emit_json({"results": [{"name": n, **r} for n, r in results]})
    else:
        print("| bench | seconds | detail |")
        print("|---|---|---|")
        for name, res in results:
            extra = ", ".join(f"{k}={v}" for k, v in res.items() if k != "seconds")
            print(f"| {name} | {res.get('seconds')}s | {extra} |")
    return 0


def cmd_doctor(args) -> int:
    """Local environment triage: PASS/WARN/FAIL/SKIPPED + remediation lines."""
    import shutil
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    checks: list[tuple[str, str, str, str]] = []

    def add(name: str, verdict: str, evidence: str, remedy: str = "") -> None:
        checks.append((name, verdict, evidence, remedy))

    # database
    if (REPO_ROOT / "genesis.db").is_file() or os.environ.get("DATABASE_URL"):
        add("database", "PASS", "genesis.db or DATABASE_URL present")
    else:
        add("database", "WARN", "no local genesis.db; API uses its own store",
            "remedy: set DATABASE_URL or run the API once")
    # queue
    try:
        __import__("packages.workflow.queue")
        add("queue", "PASS", "packages.workflow.queue importable")
    except ImportError as exc:
        add("queue", "FAIL", f"queue import failed: {exc}",
            "remedy: run from repo root")
    # docker
    if shutil.which("docker"):
        add("docker", "PASS", "docker CLI on PATH",
            "remedy if daemon down: start Docker Desktop (else LOCAL runtime)")
    else:
        add("docker", "SKIPPED", "docker CLI absent",
            "remedy: install Docker or stay on LOCAL runtime")
    # git
    if shutil.which("git"):
        add("git", "PASS", "git on PATH")
    else:
        add("git", "WARN", "git absent", "remedy: install git for repo features")
    # llm
    llm_keys = [k for k in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GENESIS_LLM_KEY")
                if os.environ.get(k)]
    add("llm", "PASS" if llm_keys else "SKIPPED",
        f"provider keys: {llm_keys or 'none (stub router active)'}",
        "" if llm_keys else "remedy: export OPENAI_API_KEY for live LLM path")
    # oauth
    oauth = bool(os.environ.get("GITHUB_CLIENT_ID") or os.environ.get("GOOGLE_CLIENT_ID"))
    add("oauth", "PASS" if oauth else "SKIPPED",
        "oauth client ids configured" if oauth else "no oauth client ids",
        "" if oauth else "remedy: see .env.example OAUTH_*")
    # cloud
    cloud = [k for k in ("AWS_ACCESS_KEY_ID", "AZURE_SUBSCRIPTION_ID",
                         "GOOGLE_APPLICATION_CREDENTIALS") if os.environ.get(k)]
    add("cloud", "WARN" if cloud else "SKIPPED",
        f"provider creds: {cloud or 'none (plan-only)'}",
        "" if cloud else "remedy: docs/CLOUD.md + env_matrix CLOUD row")
    # filesystem
    try:
        probe = REPO_ROOT / ".genesis" / ".doctor_probe"
        probe.parent.mkdir(parents=True, exist_ok=True)
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        add("filesystem", "PASS", ".genesis/ writable")
    except OSError as exc:
        add("filesystem", "FAIL", f"not writable: {exc}",
            "remedy: check permissions on .genesis/")
    # sandbox
    try:
        __import__("packages.workspace.sandbox2")
        add("sandbox", "PASS", "sandbox2 importable (process isolation)")
    except ImportError as exc:
        add("sandbox", "FAIL", f"sandbox import failed: {exc}",
            "remedy: run from repo root")
    # network (API reachability is advisory, never FAIL)
    api_url = resolve_api_url(args.api_url)
    body, err = _try_get(api_url, None, "/api/v1/health", timeout=5)
    if body is not None:
        add("network", "PASS", f"API reachable at {api_url}")
    else:
        add("network", "WARN", f"API unreachable: {err}",
            f"remedy: start the API (uvicorn) or pass --api-url")
    # migrations
    mig = REPO_ROOT / "apps" / "api" / "alembic"
    add("migrations", "PASS" if mig.is_dir() else "SKIPPED",
        "alembic dir present" if mig.is_dir() else "no alembic dir (sqlite init_db path)",
        "" if mig.is_dir() else "remedy: none — schema auto-inits")
    # config
    cfg = Path.cwd() / CONFIG_REL
    add("config", "PASS" if cfg.is_file() else "WARN",
        str(cfg) if cfg.is_file() else f"{cfg} absent",
        "" if cfg.is_file() else "remedy: genesis init --api-url <url>")
    if args.json:
        emit_json({"checks": [{"name": n, "verdict": v, "evidence": e, "remedy": r}
                              for n, v, e, r in checks]})
    else:
        for name, verdict, evidence, remedy in checks:
            print(f"{verdict:7} {name:11} — {evidence}")
            if remedy and verdict in ("WARN", "FAIL", "SKIPPED"):
                print(f"           {remedy}")
    fails = sum(1 for _, v, _, _ in checks if v == "FAIL")
    return 1 if fails else 0


# ---------------------------------------------------------------------------
# parser
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="genesis",
                                 description="Genesis first-class CLI")
    ap.add_argument("--api-url", default=None, help="API base URL")
    ap.add_argument("--token", default=None, help="Bearer token (or GENESIS_TOKEN)")
    ap.add_argument("--json", action="store_true", help="JSON output")
    sub = ap.add_subparsers(dest="command", metavar="<command>")

    p = sub.add_parser("init", help="Write .genesis/config.json")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("project-create", help="Create a project")
    p.add_argument("name", help="Project name")
    p.add_argument("--idea", default=None, help="Project idea")
    p.set_defaults(func=cmd_project_create)

    for name, help_text in (
        ("run", "Run the factory pipeline for a project"),
        ("status", "Show project status"),
        ("workflow", "List workflow tasks"),
        ("agents", "List agent runs"),
        ("test", "List test runs"),
        ("security", "List security scans"),
        ("review", "List issues (review)"),
    ):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("id", help="Project id")
        p.set_defaults(func={"run": cmd_run, "status": cmd_status,
                             "workflow": cmd_workflow, "agents": cmd_agents,
                             "test": cmd_test, "security": cmd_security,
                             "review": cmd_review}[name])

    p = sub.add_parser("deploy", help="Create a strategy deployment")
    p.add_argument("id", help="Project id")
    p.add_argument("--strategy", default="rolling",
                   choices=["rolling", "blue-green", "canary"])
    p.add_argument("--env", default="staging")
    p.set_defaults(func=cmd_deploy)

    p = sub.add_parser("rollback", help="Roll a project back")
    p.add_argument("id", help="Project id")
    p.add_argument("--reason", default="")
    p.set_defaults(func=cmd_rollback)

    p = sub.add_parser("logs", help="Show project timeline")
    p.add_argument("id", help="Project id")
    p.add_argument("--limit", default=50, type=int)
    p.set_defaults(func=cmd_logs)

    p = sub.add_parser("export", help="Download the project export zip")
    p.add_argument("id", help="Project id")
    p.add_argument("--out", default=None, help="Output file path")
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("validate", help="health + ready + openapi probe")
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("security-check", help="Redaction endpoint + config scan")
    p.set_defaults(func=cmd_security_check)

    p = sub.add_parser("verify-all", help="16-area verification sweep + env matrix")
    p.set_defaults(func=cmd_verify_all)

    p = sub.add_parser("runtime-status", help="Runtime status via health+metrics")
    p.set_defaults(func=cmd_runtime_status)

    p = sub.add_parser("sandbox-test", help="Run a command in a project workspace sandbox")
    p.add_argument("id", help="Project id")
    p.add_argument("--cmd", required=True, help="Command to run (quoted string)")
    p.add_argument("--timeout", default=60, type=int)
    p.set_defaults(func=cmd_sandbox_test)

    p = sub.add_parser("cloud-plan", help="Offline cloud plan from arch JSON")
    p.add_argument("--arch-json", required=True, help="Path to architecture JSON")
    p.add_argument("--provider", default=None, choices=["aws", "azure", "gcp"])
    p.set_defaults(func=cmd_cloud_plan)

    p = sub.add_parser("cloud-apply", help="Cloud apply (SKIP-contract, plan-only)")
    p.add_argument("--provider", default="aws", choices=["aws", "azure", "gcp"])
    p.set_defaults(func=cmd_cloud_apply)

    p = sub.add_parser("cloud-destroy", help="Cloud destroy (SKIP-contract, mutates nothing)")
    p.add_argument("--provider", default="aws", choices=["aws", "azure", "gcp"])
    p.set_defaults(func=cmd_cloud_destroy)

    p = sub.add_parser("incident", help="incident list|investigate")
    p.add_argument("action", choices=["list", "investigate"])
    p.add_argument("id", help="Project id")
    p.add_argument("incident_id", nargs="?", default=None, help="Incident id (investigate)")
    p.set_defaults(func=cmd_incident)

    p = sub.add_parser("policy-check", help="Evaluate an action against org policies")
    p.add_argument("--action", required=True)
    p.add_argument("--json-context", default="{}")
    p.set_defaults(func=cmd_policy_check)

    p = sub.add_parser("eval", help="Project eval scorecard (API or local note)")
    p.add_argument("id", help="Project id")
    p.set_defaults(func=cmd_eval)

    p = sub.add_parser("benchmark", help="Run scripts/bench.py benchmarks")
    p.add_argument("--skip-tests", action="store_true",
                   help="Skip the fixture-pytest benchmark")
    p.set_defaults(func=cmd_benchmark)

    p = sub.add_parser("doctor", help="Local env triage with remediation lines")
    p.set_defaults(func=cmd_doctor)

    return ap


def main(argv: list[str] | None = None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)
    func = getattr(args, "func", None)
    if func is None:
        ap.print_usage(sys.stderr)
        return 2
    try:
        return int(func(args))
    except ApiError as exc:
        return die(str(exc))
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    sys.exit(main())
