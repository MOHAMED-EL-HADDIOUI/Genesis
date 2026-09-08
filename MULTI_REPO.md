# Multi-Repo (v0.4)

`packages/repos/`: `graphset.py` (RepositorySet, RepositoryGraph,
CrossRepoChangePlan, monorepo|polyrepo|hybrid detection),
`hosting.py` (GitHub/GitLab/Bitbucket behind one interface — real REST shapes,
opt-in live), `webhooks.py` (HMAC verify + push/PR/issue/release/deployment →
pipeline job), `reviewbot.py` (diff→impact→tests→security→arch→file:line
comments), `triage.py` (bug/feature/security/performance/docs/dependency/
incident/debt + priority/severity/complexity/components/agent).

API (`routers/repos.py`): repositories/links CRUD, layout detect, webhooks
receiver, review, triage, issue→PR (merge only with policy permit + approval).
Cross-repo deploy: backend change → contract impact → frontend affected →
integration tests → coordinated release (CrossRepoChangePlan). Tests:
`tests/test_repos.py` (stub hosting servers; live hosting SKIPPED w/o tokens).
