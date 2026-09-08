# SLOs (v0.4)

`packages/prodops/slo.py` + `slos` table: define availability / latency_p95_ms
/ error_rate per window; `POST .../slos/:id/evaluate` checks measurements and
returns breaches. SLOs gate promotion: a breaching window blocks staging→prod
and feeds canary abort signals (`packages/prodops/canary.py` steps
10→25→50→100 with measure/compare; abort on error↑, latency regression, health
or resource anomaly; checks in `canary_checks`).

Deployment risk score (`riskscore.py`: change size, services, sensitivity,
migration, incident rate, test/agent confidence → 0–100 + band) sets approval
strength. Tests: `tests/test_prodops.py`.
