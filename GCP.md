# GCP Provider (v0.4)

Implemented in `packages/cloud/gcp.py`: Artifact Registry, Cloud Run/GKE,
Cloud SQL, Cloud Storage, Secret Manager, Cloud Monitoring, IAM, Networking —
same lifecycle as AWS.md.

Status: SKIPPED live (no GOOGLE_APPLICATION_CREDENTIALS here). Opt-in via
credentials; offline paths tested in `tests/test_cloud.py`.
