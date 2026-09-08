# PRD — Restaurant SaaS demo (Genesis dogfood scope)

## Overview
SaaS for restaurant groups: auth, subscriptions, dashboards, team management, analytics.
Generated end-to-end by Genesis via `scripts/demo.ps1`.

## Personas / journeys
Owner: sign up -> create org -> subscribe -> invite managers -> view revenue dashboard.
Manager: manage menu/tables/staff shifts -> see daily analytics. Viewer: read-only reports.

## Features (MVP)
1. Email/password auth + org RBAC (owner/admin/developer/reviewer/viewer).
2. Projects model for restaurant onboarding (CRUD, state machine).
3. Menu/table/order entities; subscription plan field; dashboard metrics endpoint.
4. Pipeline run producing artifacts (PRD, architecture, openapi, schema, src, tests, security report).
5. Quality gates: build+tests+security required, 0 critical, 0 secrets.

## Acceptance criteria
- register->login->me works; bad creds 401; cross-tenant 403 (tests/test_auth.py).
- idea->requirements->arch->implement->test->security->deploy reaches COMPLETED (tests/test_e2e_lite.py).
- Coverage>=70 aspirational; MVP gates enforced.

## KPIs / edge cases / rules
Time-to-COMPLETED < 5 min local; duplicate org names allowed; empty idea rejected 422;
budgets pause pipeline with event + audit.
