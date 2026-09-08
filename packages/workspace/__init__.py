"""Isolated project workspaces + autonomous repair loop + workspace intel (v2).

Stdlib-only. Components:

- :mod:`packages.workspace.sandbox2` — temp-isolated command execution.
- :mod:`packages.workspace.manager` — workspace lifecycle (create/run/diff/commit/rollback/destroy).
- :mod:`packages.workspace.patch` — unified-diff generation + guarded apply.
- :mod:`packages.workspace.classify` — failure classification + agent routing.
- :mod:`packages.workspace.fixloop` — evidence-first autonomous repair loop.
- :mod:`packages.workspace.impact` — test-impact analysis via AST import graph.
- :mod:`packages.workspace.intel2` — workspace symbol/call-graph intelligence.
"""

from __future__ import annotations

__version__ = "0.3.0"
__all__ = ["sandbox2", "manager", "patch", "classify", "fixloop", "impact", "intel2"]
