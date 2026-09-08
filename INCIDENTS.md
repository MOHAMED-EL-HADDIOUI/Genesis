# Incidents (v0.4)

Tables `incidents` + `incident_events` (+ `postmortems`). Lifecycle: signal →
detect → correlate (deployment/commit/agent/file/metric/log/trace/user impact →
causal timeline) → diagnose → impact → mitigate → rollback/fix → verify →
postmortem (`POSTMORTEM.md` sections: incident/impact/timeline/root cause/
contributing/detection/mitigation/resolution/lessons/prevention).

API (`routers/knowledge.py` + `routers/prodops.py`): incidents CRUD,
`.../incidents/from-deployment` (failed/rolled_back → incident, else 409),
`.../incidents/:id/resolve` (diagnosis + resolution → postmortem stored),
`.../incidents/:id/postmortem`. Autonomous rollback only when policy allows +
confidence met + degradation verified + target known. Tests:
`tests/test_knowledge.py`, `tests/test_prodops.py`, golden v040 steps 16–22.
