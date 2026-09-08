# DEPLOYMENT

## Local
`scripts/setup.ps1`, then `scripts/dev.ps1` (uvicorn :8000 + vite :5173).

## Compose (staging-like)
```powershell
docker compose -f infrastructure/docker/docker-compose.yml up --build
```
api :8000 (healthchecked), web :5173 via nginx, worker shares `genesis-data` volume.

## Staging / Prod (k8s)
`kubectl apply -f infrastructure/kubernetes/` (deployments with liveness/readiness
probes + cpu/mem limits; api ClusterIP, web LoadBalancer). Secrets via
`genesis-secrets`. Strategy: Rolling; Blue/Green: deploy `genesis-api-green`,
shift Service selector after `/ready` + smoke tests; Canary: 10% -> 50% -> 100%.

## Rollback
Every AI patch keeps a rollback point; `POST /api/v1/projects/:id/rollback`;
k8s `kubectl rollout undo deploy/genesis-api`; compose: re-tag previous image.

## Terraform
`infrastructure/terraform/main.tf` (docker provider example): staging/prod via
`environment`, `api_image`, `web_image`, `database_url` variables.
