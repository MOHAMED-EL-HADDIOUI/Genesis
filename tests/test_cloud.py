"""CLOUD PROVIDERS + INFRA PLAN + TERRAFORM + COST tests (v0.4 C3).

Package-level (offline, deterministic) + additive router checks. Live
apply/destroy paths without credentials must SKIP honestly (HTTP 409 with
``code: no_credentials``) — never fake success.
"""
import hashlib
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for candidate in (ROOT, ROOT / "apps" / "api"):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))
if str(ROOT / "packages") not in sys.path:
    sys.path.insert(0, str(ROOT / "packages"))

from packages.cloud.aws import AwsProvider  # noqa: E402
from packages.cloud.azure import AzureProvider  # noqa: E402
from packages.cloud.base import UnavailableError, ownership_labels  # noqa: E402
from packages.cloud.cost import BudgetGuard, CostEstimator, CostMonitor  # noqa: E402
from packages.cloud.gcp import GcpProvider  # noqa: E402
from packages.cloud.plan import build_plan, plan_hash  # noqa: E402
from packages.cloud.terraform import (  # noqa: E402
    generate,
    policy_validate,
    run_terraform,
    terraform_available,
    validate_hcl,
)

from .conftest import auth_headers, register_and_login, require_app  # noqa: E402

ARCH = {"services": ["api", "web"], "db": "postgres",
        "regions": ["us-east-1"], "environment": "staging"}
CTX = {"project_id": "p1", "deployment_id": "d1", "org_id": "o1",
       "region": "us-east-1", "environment": "staging"}

_PROVIDERS = {"aws": AwsProvider(), "azure": AzureProvider(), "gcp": GcpProvider()}


# ---------------------------------------------------------------------------
# descriptors: ownership labels on every resource, all providers
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["aws", "azure", "gcp"])
def test_descriptor_ownership_labels_all_providers(name):
    descs = _PROVIDERS[name].plan(ARCH, CTX)
    assert len(descs) >= 7
    for desc in descs:
        labels = desc.get("labels") or {}
        assert labels.get("genesis-project") == "p1", desc
        assert labels.get("genesis-deployment") == "d1", desc
        assert labels.get("genesis-org") == "o1", desc
        assert labels.get("genesis-managed") == "true", desc


def test_ownership_labels_helper_defaults():
    labels = ownership_labels("", "", "")
    assert set(labels) == {"genesis-project", "genesis-deployment",
                           "genesis-org", "genesis-managed"}


@pytest.mark.parametrize("name", ["aws", "azure", "gcp"])
def test_capability_registries_nonempty(name):
    prov = _PROVIDERS[name]
    caps = prov.capabilities()
    assert len(caps) >= 8
    for service, actions in caps.items():
        assert "plan" in actions, service
        assert "destroy" in actions, service


# ---------------------------------------------------------------------------
# plan determinism
# ---------------------------------------------------------------------------

def test_plan_determinism_same_input_same_hash():
    first = build_plan(ARCH, provider="aws", project_id="p1",
                       deployment_id="d1", org_id="o1")
    second = build_plan(dict(ARCH, regions=["us-east-1"]), provider="aws",
                        project_id="p1", deployment_id="d1", org_id="o1")
    assert plan_hash(first["markdown"]) == plan_hash(second["markdown"])
    assert first["markdown"] == second["markdown"]


def test_plan_markdown_sections():
    built = build_plan(ARCH, provider="aws", project_id="p1", org_id="o1")
    text = built["markdown"]
    for section in ("## resources", "## dependencies", "## regions",
                    "## networking", "## iam", "## cost",
                    "## security risks", "## failure risks", "## rollback"):
        assert section in text, section
    assert "INFRASTRUCTURE_PLAN" in text
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    assert plan_hash(text) == digest


def test_plan_unknown_provider_falls_back_to_aws():
    built = build_plan(ARCH, provider="nope", project_id="p1", org_id="o1")
    assert built["plan"]["provider"] == "aws"


# ---------------------------------------------------------------------------
# cost math + guard
# ---------------------------------------------------------------------------

def test_cost_math_spot_checks():
    descs = AwsProvider().plan({"services": ["api"], "db": "postgres"}, CTX)
    estimate = CostEstimator().estimate(descs)
    assert estimate["currency"] == "USD"
    assert estimate["estimates"] is True
    by_service = {i["service"]: i["monthly_usd"] for i in estimate["items"]}
    assert by_service["rds"] == 15.0
    assert by_service["s3"] == 2.0
    assert estimate["total_monthly_usd"] == round(sum(by_service.values()), 2)
    # Embedded rate-table lookup matches descriptor-carried rates.
    assert estimate["total_monthly_usd"] == round(
        sum(float(d.get("estimated_monthly_usd") or 0.0) for d in descs), 2)


def test_guard_allows_small_estimate():
    verdict = BudgetGuard().verdict(20.0)
    assert verdict["allowed"] is True
    assert verdict["blocked"] is False
    assert verdict["requires_approval"] is False


def test_guard_blocks_over_budget():
    guard = BudgetGuard(project_monthly_cap=50.0, deployment_estimate_cap=40.0,
                        approval_threshold=10.0)
    verdict = guard.verdict(500.0)
    assert verdict["blocked"] is True
    assert verdict["allowed"] is False
    assert any("cap" in reason or "exceeds" in reason for reason in verdict["reasons"])


def test_guard_approval_threshold_trips():
    guard = BudgetGuard(project_monthly_cap=500.0, deployment_estimate_cap=200.0,
                        approval_threshold=100.0)
    verdict = guard.verdict(120.0)
    assert verdict["blocked"] is False
    assert verdict["requires_approval"] is True


def test_cost_monitor_tracks_cloud_quotas(tmp_path, monkeypatch):
    import sqlite3
    db_file = tmp_path / "cost.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    conn = sqlite3.connect(str(db_file))
    conn.row_factory = sqlite3.Row
    try:
        monitor = CostMonitor()
        tracked = monitor.track(conn, "o1", "p1", {"compute": 55.0, "db": 15.0})
        assert tracked["total_monthly_usd"] == 70.0
        rows = conn.execute(
            "SELECT kind FROM quotas WHERE org_id='o1' AND project_id='p1'").fetchall()
        kinds = {r[0] for r in rows}
        assert "cloud:compute" in kinds and "cloud:db" in kinds
        summary = monitor.summary(conn, "o1", "p1")
        assert summary["categories"]["compute"] == 55.0
        assert summary["total_monthly_usd"] == 70.0
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# terraform: gen layout + offline validation + policy
# ---------------------------------------------------------------------------

def test_terraform_gen_layout_and_offline_pass():
    descs = AwsProvider().plan(ARCH, CTX)
    gen = generate("aws", descs, environment="staging")
    files = gen["files"]
    assert "main.tf" in files
    assert "variables.tf" in files
    assert "outputs.tf" in files
    assert "backend.tf" in files
    assert "providers.tf" in files
    assert any(p.startswith("modules/") for p in files)
    assert any(p.startswith("envs/") for p in files)
    assert "s3" in files["backend.tf"]
    result = validate_hcl(files)
    assert result["ok"] is True, result["errors"]
    for pname, backend in (("azure", "azurerm"), ("gcp", "gcs")):
        prov = _PROVIDERS[pname]
        gen2 = generate(pname, prov.plan(ARCH, CTX))
        assert backend in gen2["files"]["backend.tf"]
        assert validate_hcl(gen2["files"])["ok"] is True


def test_terraform_policy_validate_clean_and_violations():
    descs = AwsProvider().plan(ARCH, CTX)
    clean = policy_validate(descs)
    assert clean["ok"] is True, clean["violations"]
    bad = [dict(descs[0], config={"ingress": [{"port": 22, "cidr": "0.0.0.0/0"}]})]
    result = policy_validate(bad)
    assert result["ok"] is False
    assert any("0.0.0.0/0" in v for v in result["violations"])


def test_terraform_run_skips_honestly_without_binary(monkeypatch):
    monkeypatch.setattr("packages.cloud.terraform.shutil.which", lambda _name: None)
    descs = AwsProvider().plan(ARCH, CTX)
    gen = generate("aws", descs)
    result = run_terraform(gen["files"])
    assert result["status"] == "SKIPPED"
    assert result["reason"]
    probe = terraform_available()
    assert probe["ok"] is False
    assert probe["reason"]


# ---------------------------------------------------------------------------
# fail-closed apply + probes (no creds on this machine)
# ---------------------------------------------------------------------------

def _strip_cloud_creds(monkeypatch):
    for var in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY",
                "AZURE_CLIENT_ID", "AZURE_CLIENT_SECRET", "AZURE_TENANT_ID",
                "GOOGLE_APPLICATION_CREDENTIALS", "GCP_PROJECT"):
        monkeypatch.delenv(var, raising=False)


@pytest.mark.parametrize("name", ["aws", "azure", "gcp"])
def test_apply_without_creds_raises_unavailable(monkeypatch, name):
    _strip_cloud_creds(monkeypatch)
    prov = _PROVIDERS[name]
    descs = prov.plan(ARCH, CTX)
    with pytest.raises(UnavailableError) as excinfo:
        prov.apply(descs, CTX)
    assert getattr(excinfo.value, "code", "") in ("no_credentials",) or \
        "no_credentials" in str(getattr(excinfo.value, "details", {}))


@pytest.mark.parametrize("name", ["aws", "azure", "gcp"])
def test_credential_probes_report_offline(monkeypatch, name):
    _strip_cloud_creds(monkeypatch)
    probe = _PROVIDERS[name].credential_probe()  # must not raise
    assert probe["ok"] is False
    assert probe["reason"]


@pytest.mark.parametrize("name", ["aws", "azure", "gcp"])
def test_destroy_returns_reversed_plan(name):
    prov = _PROVIDERS[name]
    descs = prov.plan(ARCH, CTX)
    plan = prov.destroy(descs, CTX)
    assert [d["name"] for d in plan] == [d["name"] for d in reversed(descs)]
    assert all(d["action"] == "destroy" for d in plan)


# ---------------------------------------------------------------------------
# router (additive, tenant-scoped)
# ---------------------------------------------------------------------------

def _make_project(client, token):
    r = client.post("/api/v1/projects", json={"name": "Cloud Shop", "idea": "cloud"},
                    headers=auth_headers(token))
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


def test_router_providers_lists_capabilities_and_probes(client):
    require_app()
    token, _, _ = register_and_login(client)
    r = client.get("/api/v1/cloud/providers", headers=auth_headers(token))
    assert r.status_code == 200, r.text
    names = {p["name"] for p in r.json()["providers"]}
    assert {"aws", "azure", "gcp"} <= names
    for entry in r.json()["providers"]:
        assert "capabilities" in entry and "credential" in entry
        assert "ok" in entry["credential"] and "reason" in entry["credential"]


def test_router_plan_writes_markdown(client):
    require_app()
    token, _, _ = register_and_login(client)
    pid = _make_project(client, token)
    r = client.post(f"/api/v1/projects/{pid}/cloud/plan",
                    json={"provider": "aws", "arch": ARCH},
                    headers=auth_headers(token))
    assert r.status_code == 200, r.text
    body = r.json()
    assert "INFRASTRUCTURE_PLAN.md" in body["path"]
    assert Path(body["path"]).is_file()
    assert "## rollback" in body["markdown"]
    again = client.post(f"/api/v1/projects/{pid}/cloud/plan",
                        json={"provider": "aws", "arch": ARCH},
                        headers=auth_headers(token)).json()
    assert again["hash"] == body["hash"]


def test_router_estimate_guard_blocks_over_budget(client):
    require_app()
    token, _, _ = register_and_login(client)
    pid = _make_project(client, token)
    ok = client.post(f"/api/v1/projects/{pid}/cloud/estimate",
                     json={"provider": "aws", "arch": ARCH},
                     headers=auth_headers(token))
    assert ok.status_code == 200, ok.text
    assert ok.json()["estimate"]["total_monthly_usd"] > 0
    blocked = client.post(
        f"/api/v1/projects/{pid}/cloud/estimate",
        json={"provider": "aws", "arch": ARCH,
              "guard": {"project_monthly_cap": 1.0, "deployment_estimate_cap": 1.0,
                        "approval_threshold": 0.5}},
        headers=auth_headers(token))
    assert blocked.status_code == 402, blocked.text


def test_router_terraform_returns_files_and_validation(client):
    require_app()
    token, _, _ = register_and_login(client)
    pid = _make_project(client, token)
    r = client.post(f"/api/v1/projects/{pid}/cloud/terraform",
                    json={"provider": "gcp", "arch": ARCH},
                    headers=auth_headers(token))
    assert r.status_code == 200, r.text
    body = r.json()
    assert "main.tf" in body["files"]
    assert body["offline_validation"]["ok"] is True
    assert body["policy"]["ok"] is True


def test_router_apply_destroy_skip_without_creds(client, monkeypatch):
    require_app()
    _strip_cloud_creds(monkeypatch)
    # Belt-and-braces: force probes offline even if the CI host has creds.
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "")
    token, _, _ = register_and_login(client)
    pid = _make_project(client, token)
    for action in ("apply", "destroy"):
        r = client.post(f"/api/v1/projects/{pid}/cloud/{action}",
                        json={"provider": "aws", "arch": ARCH},
                        headers=auth_headers(token))
        assert r.status_code == 409, f"{action}: {r.status_code} {r.text}"
        assert r.json()["error"]["code"] == "no_credentials", r.text
        assert "SKIPPED" in r.json()["error"]["message"], r.text


def test_router_cross_tenant_forbidden(client):
    require_app()
    token_a, _, _ = register_and_login(client)
    token_b, _, _ = register_and_login(client)
    pid = _make_project(client, token_a)
    r = client.post(f"/api/v1/projects/{pid}/cloud/plan",
                    json={"provider": "aws", "arch": ARCH},
                    headers=auth_headers(token_b))
    assert r.status_code in (403, 404), r.text


def test_router_unauthenticated_rejected(client):
    require_app()
    assert client.get("/api/v1/cloud/providers").status_code == 401
