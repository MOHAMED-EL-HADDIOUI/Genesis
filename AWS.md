# AWS Provider (v0.4)

Implemented in `packages/cloud/aws.py`: ECR, ECS, EKS, RDS, S3, Secrets
Manager, CloudWatch, IAM, VPC descriptor builders with `genesis-*` ownership
labels and credential_probe (env/role chain).

Lifecycle per resource: plan → cost → policy → approval → apply → verify →
rollback/cleanup. `apply()` raises UnavailableError without credentials and
performs zero mutations (tested). Terraform target: EKS + RDS + S3 backend
(see `packages/cloud/terraform.py`, CLOUD.md).

Status: SKIPPED live (no AWS_ACCESS_KEY_ID here). Opt-in: set credentials and
run `tests/test_cloud.py -k aws_live` (skips cleanly when absent).
