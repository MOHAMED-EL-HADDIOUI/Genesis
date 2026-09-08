# Azure Provider (v0.4)

Implemented in `packages/cloud/azure.py`: Container Registry, Container
Apps/AKS, PostgreSQL, Blob Storage, Key Vault, Monitor, Managed Identity,
Networking — same descriptor/ownership/guard lifecycle as AWS.md.

Status: SKIPPED live (no AZURE_SUBSCRIPTION_ID here). Opt-in via credentials;
offline plan/estimate/terraform paths tested in `tests/test_cloud.py`.
