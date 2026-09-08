# Disaster Recovery (v0.4)

Covered: database, worker, API, queue, object-storage, cloud-API, region,
deployment-corruption failures → recover to consistent state (durable
checkpoints + DLQ resume + rollback). Backup scope (`packages/prodops/backup.py`
+ `backups` table): database, artifact metadata, workflow state, audit logs,
configuration. Pipeline: backup → restore test → integrity validation → report
(`POST .../backups`, `.../:id/restore-test`, report endpoint); restore is
actually exercised in `tests/test_recovery.py` (DB file swap, engine resume,
DLQ resume, backup roundtrip, corrupted-deploy rollback).

RTO/RPO are policy inputs, not hard claims: see OPERATIONS.md. No multi-region
failover is implemented (BLOCKED: needs cloud account) — documented, not
faked.
