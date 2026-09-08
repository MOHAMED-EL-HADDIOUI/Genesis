# CONTRIBUTING
1. Small modules, typed Python, pydantic v2 at boundaries, parameterized SQL, no `eval`.
2. TS strict, functional components, tokens in `tokens.css`.
3. Tests first: `python -m pytest tests -q` must pass; backend-absent skips are allowed, new failures are not.
4. Audit-log every mutation; version every artifact.
5. Ask first: schema changes, new deps, CI changes. Never: commit secrets, run generated code unsandboxed, prod deploy without approval, fake test reports.
