"""LLM context sanitizer.

Design note (as required by the B4 spec): ``ContextSanitizer`` lives in
``packages/llm`` — not ``packages/security`` — because it guards the
LLM trust boundary (what leaves the building inside prompts), whereas
``packages/security/redact.py`` guards what gets *persisted* (logs,
audit, issues, events). The sanitizer reuses the security patterns but
adds data classification, file dropping, and a policy log so every LLM
call can explain what was withheld and why. Stdlib only.
"""

from __future__ import annotations

import re
from typing import Any

_INTERNAL_RE = re.compile(
    r"(?i)(internal|confidential|proprietary|do not (share|distribute)|"
    r"@[A-Za-z0-9.\-]+\.[A-Za-z]{2,})"
)


def _redact():
    """Import the security redactor (server *and* repo-root layouts)."""
    try:
        from packages.security import redact as m  # type: ignore
        return m
    except Exception:
        pass
    try:
        from security import redact as m2  # type: ignore
        return m2
    except Exception:
        return None


class ContextSanitizer:
    """Classify data and minimize LLM context to safe, relevant snippets."""

    def __init__(self, max_chars_per_file: int = 1500, max_total_chars: int = 12000):
        self.max_chars_per_file = max(100, int(max_chars_per_file))
        self.max_total_chars = max(500, int(max_total_chars))

    # -- classification ----------------------------------------------------
    def classify_data(self, text: str) -> str:
        """Return ``secret`` | ``internal`` | ``public`` for ``text``."""
        content = str(text or "")
        if not content.strip():
            return "public"
        mod = _redact()
        if mod is not None:
            _, count = mod.redact(content)
            if count:
                return "secret"
        else:  # last-resort inline check when the package is unavailable
            if re.search(r"sk-[A-Za-z0-9\-]{8,}|AKIA[0-9A-Z]{16}|BEGIN .*PRIVATE KEY", content):
                return "secret"
        if _INTERNAL_RE.search(content):
            return "internal"
        return "public"

    # -- minimization ------------------------------------------------------
    def sanitize_for_llm(
        self,
        text: str,
        files: list[Any] | dict[str, str] | None = None,
    ) -> tuple[str, dict[str, Any]]:
        """Minimize ``(text, files)`` to LLM-safe context.

        Returns ``(clean, policy_log)`` where ``policy_log`` is
        ``{redactions, dropped_files, kept_tokens}``. Secret-classified
        files are dropped (path recorded); kept files are truncated to
        relevant head snippets.
        """
        mod = _redact()
        clean_text, redactions = mod.redact(str(text or "")) if mod else (str(text or ""), 0)

        if isinstance(files, dict):
            items = [{"path": k, "content": v} for k, v in files.items()]
        else:
            items = [f for f in (files or []) if isinstance(f, dict)]

        dropped: list[str] = []
        kept_snippets: list[str] = []
        for f in items:
            path = str(f.get("path") or "unknown")
            content = str(f.get("content") or "")
            if self.classify_data(content) == "secret":
                dropped.append(path)
                if mod is not None:
                    redactions += mod.redact(content)[1]
                continue
            snippet = content[: self.max_chars_per_file]
            if len(content) > self.max_chars_per_file:
                snippet += "\n…[truncated]"
            kept_snippets.append(f"--- {path} ---\n{snippet}")

        parts = [clean_text] if clean_text.strip() else []
        parts.extend(kept_snippets)
        clean = "\n\n".join(parts)[: self.max_total_chars]
        kept_tokens = max(1, len(clean) // 4)
        policy_log = {
            "redactions": redactions,
            "dropped_files": dropped,
            "kept_tokens": kept_tokens,
        }
        return clean, policy_log
