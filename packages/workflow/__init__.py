"""Durable workflow primitives (stdlib only).

Submodules:
  - ``graph``: DAG definition + topological parallel levels.
  - ``queue``: SQLite-backed durable task queue (claim/ack/nack/schedule).
  - ``engine``: crash-safe workflow engine persisted in SQLite.
"""

from __future__ import annotations

__version__ = "0.3.0"

__all__ = ["__version__"]
