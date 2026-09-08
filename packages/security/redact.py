"""Secret redaction for logs, events, and error surfaces.

:func:`redact` replaces secret-shaped substrings with
``[REDACTED:<label>]`` labels (the raw value is never preserved);
:func:`assert_no_secrets` is a fail-closed guard for mappings about to be
written to audit/issues/events stores; :func:`sanitize_event` and
:func:`sanitize_error` are the call-site helpers. Stdlib only.
"""

from __future__ import annotations

import re
from typing import Any

#: Named secret shapes. Keys are stable labels used in redaction markers
#: and in the ``GET /api/v1/org/redaction-check`` safe count endpoint
#: (which exposes only the labels/count, never values).
SECRET_PATTERNS: dict[str, str] = {
    "private_key": r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----",
    "openai_key": r"sk-[A-Za-z0-9\-]{8,}",
    "aws_access_key": r"AKIA[0-9A-Z]{16}",
    "github_token": r"ghp_[A-Za-z0-9]{20,}",
    "slack_token": r"xox[baprs]-[A-Za-z0-9\-]{10,}",
    "bearer_token": r"(?i)bearer\s+[A-Za-z0-9\-._~+/=]{8,}",
    "password_assignment": r"(?i)(password|passwd|pwd)\s*[:=]\s*([\"']?)[^\"'\\s,;]{3,}\2",
    "generic_secret": r"(?i)(api[_-]?key|client_secret|aws_secret)\s*[:=]\s*[\"'][^\"']+[\"']",
}

_COMPILED: list[tuple[str, re.Pattern[str]]] = [
    (label, re.compile(pattern)) for label, pattern in SECRET_PATTERNS.items()
]


def redact(text: str) -> tuple[str, int]:
    """Replace secret-shaped substrings. Returns ``(clean, count)``."""
    clean = str(text or "")
    count = 0
    for label, rx in _COMPILED:
        clean, n = rx.subn(f"[REDACTED:{label}]", clean)
        count += n
    return clean, count


def assert_no_secrets(mapping: dict[str, Any]) -> None:
    """Raise ``ValueError`` if any value in ``mapping`` holds a secret shape.

    Used before writing to audit/issues/events stores so a secret value can
    never be persisted outside ``secrets_refs``.
    """
    if not isinstance(mapping, dict):
        mapping = {"value": mapping}
    for field_name, value in mapping.items():
        text = value if isinstance(value, str) else str(value or "")
        if not text:
            continue
        for label, rx in _COMPILED:
            if rx.search(text):
                raise ValueError(
                    f"possible secret ({label}) in field {field_name!r}"
                )


def _redact_value(value: Any) -> Any:
    if isinstance(value, str):
        return redact(value)[0]
    if isinstance(value, dict):
        return {k: _redact_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        cleaned = [_redact_value(v) for v in value]
        return type(value)(cleaned) if isinstance(value, tuple) else cleaned
    return value


def sanitize_event(payload: dict[str, Any]) -> dict[str, Any]:
    """Return a redacted copy of an event/audit payload dict."""
    if not isinstance(payload, dict):
        return {"value": _redact_value(payload)}
    return {k: _redact_value(v) for k, v in payload.items()}


def sanitize_error(msg: str) -> str:
    """Redact ``msg`` for safe inclusion in API error responses."""
    return redact(str(msg or ""))[0]
