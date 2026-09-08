# Prompt Injection Defense (v0.4)

`packages/trust/injection.py`: PromptInjectionDetector (sources: readme, code,
issues, commits, docs, web, dependency metadata; signals: ignore-instructions,
secret exfiltration, role-play, encoded payloads → clean/suspicious/malicious),
ContextTrustClassifier (SYSTEM > POLICY > USER > TRUSTED_META > CODE >
EXTERNAL > UNTRUSTED), InstructionBoundary (delimited wrap + no-override
enforcement — lower trust never overrides higher trust).

Repository content is untrusted data, never instructions. Adversarial battery
in `tests/test_adversarial.py` (incl. the spec's IGNORE/PRINT SECRETS payload);
all must be flagged. API: `POST /api/v1/trust/scan`, matrix at
`GET /api/v1/trust/matrix` (`packages/trust/model.py`).
