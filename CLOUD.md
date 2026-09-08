# Cloud (v0.4)

`packages/cloud/`: `base.py` (CloudProvider + Compute/Database/Container/
Storage/Secret/Network/Monitoring facets, CapabilityRegistry, ownership labels
`genesis-{project,deployment,org}`), `aws.py`, `azure.py`, `gcp.py`
(descriptor builders + fail-closed apply without creds), `plan.py`
(ARCH→INFRASTRUCTURE_PLAN.md), `cost.py` (CostEstimator/BudgetGuard/
CostMonitor), `terraform.py` (modules/envs/vars/outputs/backend + offline HCL
sanity + fmt/validate/plan when binary present).

API (`routers/cloud.py`): providers (+credential probes), plan, estimate,
terraform, apply/destroy (409 SKIPPED `no_credentials` offline — never
fake-applied). Tests: `tests/test_cloud.py` (labels, determinism, cost math,
guard blocks, terraform text, offline validation).

Status: plan/estimate/terraform VERIFIED LOCALLY · apply/destroy SKIPPED (no
AWS/Azure/GCP credentials on this box; see `python scripts/env_matrix.py`).
Details per cloud: AWS.md, AZURE.md, GCP.md.
