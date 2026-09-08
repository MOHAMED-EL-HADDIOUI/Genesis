"""METRICS (B6a): /api/v1/metrics/prom exposes all 12 series, numeric."""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
API_SRC = ROOT / "apps" / "api"
for p in (str(ROOT), str(API_SRC)):
    if p not in sys.path:
        sys.path.insert(0, p)

from tests.conftest import auth_headers, register_and_login  # noqa: E402

SERIES = [
    "genesis_workflows_total",
    "genesis_workflow_failures_total",
    "genesis_agent_runs_total",
    "genesis_agent_failures_total",
    "genesis_task_duration_ms",
    "genesis_llm_tokens",
    "genesis_llm_cost_usd",
    "genesis_build_success_total",
    "genesis_test_success_total",
    "genesis_security_findings_total",
    "genesis_deployment_success_total",
    "genesis_repair_attempts_total",
]


def test_metrics_prom_all_series_numeric(client):
    token, _, _ = register_and_login(client)
    h = auth_headers(token)
    r = client.post("/api/v1/projects",
                    json={"name": "metrics-seed", "idea": "seed"}, headers=h)
    assert r.status_code in (200, 201), r.text
    pid = r.json()["id"]
    run = client.post(f"/api/v1/projects/{pid}/run", json={}, headers=h)
    assert run.status_code in (200, 202), run.text

    prom = client.get("/api/v1/metrics/prom")
    assert prom.status_code == 200, prom.text
    assert "text/plain" in prom.headers.get("content-type", "")
    body = prom.text
    assert len(SERIES) == 12
    for name in SERIES:
        m = re.search(rf"^{name}\s+(\S+)\s*$", body, re.MULTILINE)
        assert m, f"missing series: {name}"
        float(m.group(1))  # must be numeric
    # factory run must move the headline counters off zero
    totals = {n: float(re.search(rf"^{n}\s+(\S+)\s*$", body,
                                 re.MULTILINE).group(1)) for n in SERIES}
    assert totals["genesis_workflows_total"] > 0
    assert totals["genesis_agent_runs_total"] > 0
    assert totals["genesis_build_success_total"] > 0
    assert totals["genesis_test_success_total"] > 0
    assert totals["genesis_deployment_success_total"] > 0
