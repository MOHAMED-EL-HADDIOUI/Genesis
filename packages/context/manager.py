"""Relevance manager: rank indexed files against a task string."""

from __future__ import annotations

import os
import re
from typing import Any

from .indexer import index_repo

_WORD_RE = re.compile(r"[a-zA-Z0-9_]{3,}")


def _tokens(text: str) -> set[str]:
    return {t.lower() for t in _WORD_RE.findall(text or "")}


def get_relevant(task: str, root: str, k: int = 8) -> list[dict[str, Any]]:
    """Return up to ``k`` files most relevant to ``task``."""
    index = index_repo(root)
    task_toks = _tokens(task)
    scored: list[tuple[int, str, str]] = []
    for rel in index["files"]:
        base = os.path.basename(rel).lower().replace("_", " ").replace("-", " ")
        syms = " ".join(index["symbols"].get(rel, []))
        hay = _tokens(base + " " + rel.lower().replace("/", " ") + " " + syms.lower())
        overlap = len(task_toks & hay)
        # Small boost for code/test/config files.
        boost = 1 if rel.endswith((".py", ".md", ".yaml", ".yml", ".sql")) else 0
        scored.append((overlap * 2 + boost, rel, (", ".join(index["symbols"].get(rel, [])[:5]))))
    scored.sort(key=lambda t: (-t[0], t[1]))
    out: list[dict[str, Any]] = []
    for score, rel, syms in scored[: max(1, k)]:
        out.append({"file": rel, "score": score,
                    "note": f"overlap score {score}" + (f"; symbols: {syms}" if syms else "")})
    return out
