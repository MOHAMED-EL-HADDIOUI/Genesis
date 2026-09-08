"""Prompt versioning over the ``prompt_versions`` table (v0.3 B2).

``prompt_versions`` is global (PK ``agent + version``). Seeding is
idempotent (``INSERT OR IGNORE``).
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any

try:
    from packages.runtime.registry import registry as _default_registry
except ImportError:  # pragma: no cover
    try:
        from runtime.registry import registry as _default_registry  # type: ignore[no-redef]
    except ImportError:
        _default_registry = None  # type: ignore[assignment]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _ensure_table(conn) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS prompt_versions ("
        " agent TEXT NOT NULL, version TEXT NOT NULL DEFAULT '1.0',"
        " prompt_hash TEXT NOT NULL DEFAULT '', content TEXT NOT NULL DEFAULT '',"
        " created_at TEXT NOT NULL, PRIMARY KEY (agent, version))"
    )


def ensure_prompt_versions(conn, registry=None) -> int:
    """Seed ``prompt_versions`` 1.0 rows for every registered agent.

    Content = ``[<short-hash>] <system instructions>``. Returns the
    number of newly inserted rows.
    """
    _ensure_table(conn)
    reg = registry if registry is not None else _default_registry
    names = reg.names() if reg is not None else []
    added = 0
    for name in names:
        try:
            spec = reg.get(name, "1.0")
        except KeyError:
            continue
        instructions = str(spec.get("system_instructions") or "")
        digest = hashlib.sha256(instructions.encode("utf-8")).hexdigest()
        content = f"[{digest[:12]}] {instructions}"
        cur = conn.execute(
            "INSERT OR IGNORE INTO prompt_versions(agent, version, prompt_hash, content, created_at)"
            " VALUES (?, '1.0', ?, ?, ?)",
            (name, digest, content, _now()),
        )
        if cur.rowcount and cur.rowcount > 0:
            added += 1
    try:
        conn.commit()
    except Exception:
        pass
    return added


def get_prompt(conn, agent: str, version: str = "1.0") -> dict[str, Any]:
    """Return the prompt row for ``agent``/``version`` (raises KeyError)."""
    _ensure_table(conn)
    row = conn.execute(
        "SELECT * FROM prompt_versions WHERE agent = ? AND version = ?",
        (str(agent), str(version)),
    ).fetchone()
    if row is None:
        raise KeyError(f"unknown prompt: {agent!r} version {version!r}")
    try:
        return {k: row[k] for k in row.keys()}
    except AttributeError:
        return dict(row)


__all__ = ["ensure_prompt_versions", "get_prompt"]
