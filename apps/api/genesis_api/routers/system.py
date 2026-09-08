"""Liveness, readiness, usage metrics, and the SSE event stream."""

from __future__ import annotations

import asyncio
import time

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from genesis_api.security import get_current_user

router = APIRouter(prefix="/api/v1", tags=["system"])

_STARTED = time.monotonic()


def _version() -> str:
    try:
        from genesis_api import __version__ as v

        return str(v)
    except Exception:
        return "0.1.0"


@router.get("/health")
def health():
    """Liveness probe — no dependencies, no auth."""
    return {"status": "ok", "version": _version(), "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}


@router.get("/ready")
def ready():
    """Readiness probe — verifies the SQLite database is reachable."""
    from genesis_api import db as dbmod

    try:
        with dbmod.get_db() as conn:
            conn.execute("SELECT 1").fetchone()
        db_status = "ok"
        is_ready = True
    except Exception as exc:  # noqa: BLE001 — probe must report, not raise
        db_status = f"error: {exc}"
        is_ready = False
    code = 200 if is_ready else 503
    from fastapi.responses import JSONResponse

    return JSONResponse(
        status_code=code,
        content={"ready": is_ready, "db": db_status, "version": _version()},
    )


@router.get("/metrics")
def metrics(user: dict | None = Depends(get_current_user)):
    """Return row counts per table plus process uptime (auth required)."""
    from genesis_api import db as dbmod

    tables = [
        "users", "orgs", "org_members", "projects", "workflows_tasks",
        "agent_runs", "artifacts", "files", "issues", "test_runs",
        "security_scans", "deployments", "environments", "model_usage",
        "decisions", "audit_logs", "secrets_refs", "knowledge_edges", "budgets",
    ]
    counts: dict[str, int] = {}
    with dbmod.get_db() as conn:
        for table in tables:
            try:
                row = conn.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()
                counts[table] = int(row["n"])
            except Exception:
                counts[table] = -1
    spent = 0.0
    try:
        with dbmod.get_db() as conn:
            row = conn.execute("SELECT COALESCE(SUM(cost_usd), 0) AS s FROM model_usage").fetchone()
            spent = float(row["s"] or 0.0)
    except Exception:
        spent = 0.0
    return {
        "version": _version(),
        "uptime_seconds": round(time.monotonic() - _STARTED, 3),
        "tables": counts,
        "model_spend_usd": spent,
    }


@router.get("/metrics/prom")
def metrics_prom():
    """Prometheus exposition (no auth — scrape endpoint, counts only, no values).

    Additive B6a series, computed live from existing tables. Missing tables
    yield 0 so the endpoint is total on any migration state.
    """
    from fastapi.responses import PlainTextResponse

    from genesis_api import db as dbmod

    def _one(conn, sql, args=()) -> float:
        try:
            row = conn.execute(sql, args).fetchone()
            return float(row[0] or 0)
        except Exception:
            return 0.0

    with dbmod.get_db() as conn:
        try:
            tables = {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        except Exception:
            tables = set()
        has = tables.__contains__
        workflows = _one(conn, "SELECT COUNT(*) FROM workflows_tasks") \
            + _one(conn, "SELECT COUNT(*) FROM wf_tasks") \
            + _one(conn, "SELECT COUNT(*) FROM wf_workflows")
        wf_fail = 0.0
        if has("workflows_tasks"):
            wf_fail += _one(conn, "SELECT COUNT(*) FROM workflows_tasks"
                                  " WHERE status IN ('failed','FAILED')")
        if has("wf_tasks"):
            wf_fail += _one(conn, "SELECT COUNT(*) FROM wf_tasks"
                                  " WHERE status IN ('failed','FAILED')")
        if has("wf_workflows"):
            wf_fail += _one(conn, "SELECT COUNT(*) FROM wf_workflows"
                                  " WHERE status IN ('failed','FAILED')")
        agent_runs = _one(conn, "SELECT COUNT(*) FROM agent_runs")
        agent_fail = _one(conn, "SELECT COUNT(*) FROM agent_runs"
                                " WHERE status IN ('failed','error','FAILED','ERROR')") \
            if has("agent_runs") else 0.0
        task_dur = _one(conn, "SELECT COALESCE(SUM(duration_ms),0) FROM test_runs") \
            if has("test_runs") else 0.0
        llm_tokens = (_one(conn, "SELECT COALESCE(SUM(prompt_tokens),0) FROM model_usage")
                      + _one(conn, "SELECT COALESCE(SUM(completion_tokens),0) FROM model_usage")) \
            if has("model_usage") else 0.0
        llm_cost = _one(conn, "SELECT COALESCE(SUM(cost_usd),0) FROM model_usage") \
            if has("model_usage") else 0.0
        build_ok = _one(conn, "SELECT COUNT(*) FROM artifacts") \
            if has("artifacts") else 0.0
        test_ok = _one(conn, "SELECT COUNT(*) FROM test_runs WHERE status='passed'") \
            if has("test_runs") else 0.0
        sec_find = _one(conn, "SELECT COALESCE(SUM(findings_count),0) FROM security_scans") \
            if has("security_scans") else 0.0
        dep_ok = _one(conn, "SELECT COUNT(*) FROM deployments WHERE status IN"
                            " ('deployed','healthy','live','success','staged')") \
            if has("deployments") else 0.0
        repair = 0.0
        if has("audit_logs"):
            repair += _one(conn, "SELECT COUNT(*) FROM audit_logs WHERE action LIKE '%patch%'"
                                 " OR action LIKE '%fix%' OR action LIKE '%repair%'")
        if has("issues"):
            repair += _one(conn, "SELECT COUNT(*) FROM issues"
                                 " WHERE source IN ('bug-hunter','security-agent')")

    def _fmt(v: float) -> str:
        return repr(float(v))

    series = [
        ("genesis_workflows_total", workflows),
        ("genesis_workflow_failures_total", wf_fail),
        ("genesis_agent_runs_total", agent_runs),
        ("genesis_agent_failures_total", agent_fail),
        ("genesis_task_duration_ms", task_dur),
        ("genesis_llm_tokens", llm_tokens),
        ("genesis_llm_cost_usd", llm_cost),
        ("genesis_build_success_total", build_ok),
        ("genesis_test_success_total", test_ok),
        ("genesis_security_findings_total", sec_find),
        ("genesis_deployment_success_total", dep_ok),
        ("genesis_repair_attempts_total", repair),
    ]
    lines = [f"# TYPE {name} gauge" for name, _ in series]
    lines += [f"{name} {_fmt(val)}" for name, val in series]
    return PlainTextResponse("\n".join(lines) + "\n", media_type="text/plain")


@router.get("/events")
def events(
    project_id: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=1000),
    user: dict | None = Depends(get_current_user),
):
    """Poll recent events as JSON (auth required)."""
    from genesis_api import events as eventbus

    return {"items": eventbus.list_events(project_id=project_id, limit=limit)}


@router.get("/stream")
def stream(project_id: str | None = Query(default=None), token: str | None = Query(default=None)):
    """Server-Sent Events stream of project events.

    ``EventSource`` cannot set headers, so a ``?token=`` query param is
    accepted as a best-effort credential; the stream is read-only either way.
    """
    from genesis_api import events as eventbus

    if token:
        try:
            from genesis_api.security import verify_token

            verify_token(token)
        except ValueError:
            pass

    async def _gen():
        q = eventbus.subscribe()
        try:
            # Replay recent history first so late joiners see context.
            for record in eventbus.list_events(project_id=project_id, limit=50):
                yield eventbus.format_sse(record)
            yield ": connected\n\n"
            while True:
                try:
                    record = await asyncio.to_thread(q.get, True, 15)
                except Exception:
                    yield ": heartbeat\n\n"
                    continue
                if project_id and record.get("project_id") != project_id:
                    continue
                yield eventbus.format_sse(record)
        finally:
            eventbus.unsubscribe(q)

    return StreamingResponse(_gen(), media_type="text/event-stream")
