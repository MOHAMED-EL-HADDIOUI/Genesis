# Genesis — docs index

Canonical docs live at the repo root (single source of truth):

- `../README.md` — vision, quickstart, API table, gates, demo
- `../ARCHITECTURE.md` — module inventory + decisions
- `../SYSTEM_ARCHITECTURE.md` — build-time source of truth
- `../IMPLEMENTATION_PLAN.md` — milestones + commands
- `../API.md` — endpoint reference (`/api/v1`, incl. project-scoped `/git/*`)
- `../SECURITY.md` — boundaries, controls, secret handling
- `../THREAT_MODEL.md` — STRIDE analysis
- `../DEPLOYMENT.md` — local / compose / staging / prod + rollback
- `../DESIGN_SYSTEM.md` — tokens, components, accessibility
- `../PRD.md` — demo-scope PRD (restaurant SaaS)
- `../CONTRIBUTING.md`, `../CHANGELOG.md`

This folder holds generated/visual artefacts:

- `DIAGRAMS.md` — system, pipeline, state-machine and ER diagrams (mermaid)
- `ADDENDUM_100.md` — v0.2.0: OAuth, deploy strategies, risk/search, live LLM path, git API

v0.3 autonomy docs live at the repo root (verified against code before writing):

- `../WORKFLOW_ENGINE.md` — durable DAGs (`packages/workflow`, `routers/workflows.py`)
- `../AGENT_RUNTIME.md` — registry/runner/executor/queue/state machine
- `../TOOL_SECURITY.md` — permission-gated tools + SAST
- `../SANDBOX.md` — temp-dir runner + workspace sandbox budgets
- `../REPOSITORY_ENGINE.md` — workspaces, git, index, impact/intel2
- `../POLICY_ENGINE.md` — org policies, approvals, gated promotion
- `../MODEL_ROUTING.md` — providers, ModelRouter, usage ledger, budgets
- `../MEMORY.md` — scoped memory, timeline, trace, ADRs, incidents
- `../CLI.md` — scripts + everyday commands (no Python CLI module in this cut)
- `../OPERATIONS.md` — health/metrics, budgets, deploy/promote/rollback, SSE
