# THREAT_MODEL (STRIDE)

| Component | S | T | R | I | D | E | Mitigation | Residual |
|---|---|---|---|---|---|---|---|---|
| Auth (login/register) | x | x | x | x | x | x | pbkdf2, rate limit, audit | credential stuffing -> MFA later |
| Project APIs (tenant scope) | | x | | x | | x | org_id scoping, 403+audit | IDOR regression needs contract test |
| Agent tool exec | | x | x | | x | x | permission yaml, sandbox, timeout | prompt injection -> review agent |
| Artifact store | | x | | x | | | versioning, hash, rollback | supply-chain -> signing later |
| Sandbox runner | | | | | x | x | temp-dir, env-strip, no net | container escape -> docker limits |
| Secrets/config | | | | x | | | env-only, CI grep scan | vault integration future |
| Deploy (staging->prod) | | | x | | x | | approval policy, health gates, rollback | manual approval bypass risk |
| SSE/events | | | | x | x | | auth on stream, no secrets in events | PII in logs -> redaction |
