"""SQLite-backed durable task queue (stdlib only).

:class:`QueueBackend` is the abstract contract (enqueue / claim / ack /
nack / schedule). :class:`SqliteQueue` is the durable implementation:

- ``claim`` runs inside a ``BEGIN IMMEDIATE`` transaction so only one
  worker wins a task even with concurrent claimants;
- only rows with status ``QUEUED`` (or ``RETRYING``) whose ``not_before``
  timestamp has passed are claimable (scheduled execution);
- stale ``RUNNING`` rows older than the visibility timeout are requeued
  as ``RETRYING`` before selection;
- ``nack`` retries until ``max_attempts`` is exhausted, then moves the
  row to ``FAILED`` (visible via :meth:`SqliteQueue.dlq`);
- optional per-agent / per-project concurrency limits gate claiming.
"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from abc import ABC, abstractmethod
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Iterator


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _gen_id(prefix: str = "q") -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _cutoff_iso(visibility_timeout_s: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(seconds=max(0, int(visibility_timeout_s)))
            ).isoformat(timespec="seconds")


_SCHEMA = """
CREATE TABLE IF NOT EXISTS wf_queue (
  id TEXT PRIMARY KEY,
  agent TEXT NOT NULL DEFAULT '',
  project TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'QUEUED',
  attempt INTEGER NOT NULL DEFAULT 0,
  max_attempts INTEGER NOT NULL DEFAULT 5,
  worker_id TEXT NOT NULL DEFAULT '',
  payload_json TEXT NOT NULL DEFAULT '{}',
  output_json TEXT NOT NULL DEFAULT '{}',
  error TEXT NOT NULL DEFAULT '',
  not_before TEXT NOT NULL DEFAULT '',
  started_at TEXT NOT NULL DEFAULT '',
  finished_at TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_wf_queue_claim ON wf_queue(status, not_before);
CREATE INDEX IF NOT EXISTS idx_wf_queue_agent ON wf_queue(agent, status);
"""


class QueueBackend(ABC):
    """Abstract durable-queue contract."""

    @abstractmethod
    def enqueue(self, *args: Any, **kwargs: Any) -> str:
        """Persist a task as QUEUED. Returns the task id."""

    @abstractmethod
    def claim(self, worker_id: str = "", limit: int = 1,
              visibility_timeout_s: int = 300) -> list[dict[str, Any]]:
        """Atomically claim up to ``limit`` due tasks for ``worker_id``."""

    @abstractmethod
    def ack(self, task_id: str, output: dict[str, Any] | None = None) -> dict[str, Any]:
        """Mark a claimed task COMPLETED."""

    @abstractmethod
    def nack(self, task_id: str, error: str = "") -> dict[str, Any]:
        """Record failure; retry while attempts remain else FAILED."""

    @abstractmethod
    def schedule(self, task_id: str, not_before: str) -> dict[str, Any]:
        """Defer a task until the ``not_before`` ISO timestamp."""


class SqliteQueue(QueueBackend):
    """Durable SQLite queue; ``db`` is a path, connection, or factory."""

    CLAIMABLE = ("QUEUED", "RETRYING")

    def __init__(
        self,
        db: str | sqlite3.Connection | Callable[[], sqlite3.Connection] | None = None,
        per_agent_limit: int | dict[str, int] | None = None,
        per_project_limit: int | dict[str, int] | None = None,
        limits: dict[str, Any] | None = None,
        visibility_timeout_s: int = 300,
    ) -> None:
        if limits:
            per_agent_limit = limits.get("per_agent", per_agent_limit)
            per_project_limit = limits.get("per_project", per_project_limit)
        self._per_agent = per_agent_limit
        self._per_project = per_project_limit
        self._visibility_timeout_s = max(1, int(visibility_timeout_s or 300))
        self._db = db
        self._mem_conn: sqlite3.Connection | None = None
        if db is None:
            self._mem_conn = sqlite3.connect(":memory:", check_same_thread=False)
            self._mem_conn.row_factory = sqlite3.Row
        self._ensure_schema()

    # -- connections ------------------------------------------------------

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        if self._mem_conn is not None:
            yield self._mem_conn
            self._mem_conn.commit()
            return
        if isinstance(self._db, sqlite3.Connection):
            yield self._db
            try:
                self._db.commit()
            except sqlite3.Error:
                pass
            return
        if callable(self._db):
            conn = self._db()
            try:
                conn.row_factory = sqlite3.Row
                yield conn
                conn.commit()
            except Exception:
                try:
                    conn.rollback()
                except sqlite3.Error:
                    pass
                raise
            finally:
                try:
                    conn.close()
                except sqlite3.Error:
                    pass
            return
        conn = sqlite3.connect(str(self._db), timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA busy_timeout=30000;")
            yield conn
            conn.commit()
        except Exception:
            try:
                conn.rollback()
            except sqlite3.Error:
                pass
            raise
        finally:
            conn.close()

    def _ensure_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    @staticmethod
    def _row_to_dict(row: Any) -> dict[str, Any]:
        try:
            d = {k: row[k] for k in row.keys()}
        except AttributeError:
            d = dict(row)
        for key in ("payload_json", "output_json"):
            try:
                d[key.replace("_json", "")] = json.loads(d.get(key) or "{}")
            except (ValueError, TypeError):
                d[key.replace("_json", "")] = {}
        return d

    # -- API ---------------------------------------------------------------

    def enqueue(self, *args: Any, **kwargs: Any) -> str:
        """Enqueue a task.

        Accepts ``enqueue(task_dict)`` or keyword args
        (task_id/id, agent, project, payload, max_attempts, not_before).
        """
        spec: dict[str, Any] = {}
        if args and isinstance(args[0], dict):
            spec.update(args[0])
        spec.update(kwargs)
        tid = str(spec.get("task_id") or spec.get("id") or _gen_id())
        agent = str(spec.get("agent") or "")
        project = str(spec.get("project") or spec.get("project_id") or "")
        try:
            max_attempts = max(1, int(spec.get("max_attempts", 5)))
        except (TypeError, ValueError):
            max_attempts = 5
        payload = spec.get("payload", {})
        if not isinstance(payload, dict):
            payload = {"value": payload}
        not_before = str(spec.get("not_before") or "")
        now = _now_iso()
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO wf_queue(id, agent, project, status, attempt,"
                " max_attempts, worker_id, payload_json, output_json, error,"
                " not_before, started_at, finished_at, created_at, updated_at)"
                " VALUES (?, ?, ?, 'QUEUED', 0, ?, '', ?, '{}', '', ?, '', '', ?, ?)",
                (tid, agent, project, max_attempts,
                 json.dumps(payload, default=str), not_before, now, now),
            )
        return tid

    def _limit_for(self, limits: int | dict[str, int] | None, key: str) -> int | None:
        if limits is None:
            return None
        if isinstance(limits, dict):
            val = limits.get(key)
            try:
                return None if val is None else max(1, int(val))
            except (TypeError, ValueError):
                return None
        try:
            return max(1, int(limits))
        except (TypeError, ValueError):
            return None

    def claim(self, worker_id: str = "", limit: int = 1,
              visibility_timeout_s: int | None = 300) -> list[dict[str, Any]]:
        """Claim due tasks inside a ``BEGIN IMMEDIATE`` transaction."""
        limit = max(1, int(limit or 1))
        vis = self._visibility_timeout_s if visibility_timeout_s is None \
            else max(1, int(visibility_timeout_s))
        now = _now_iso()
        claimed: list[dict[str, Any]] = []
        with self._connect() as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
            except sqlite3.Error:
                pass
            # Visibility timeout: stale RUNNING -> RETRYING.
            conn.execute(
                "UPDATE wf_queue SET status = 'RETRYING', worker_id = '',"
                " updated_at = ? WHERE status = 'RUNNING' AND started_at != ''"
                " AND started_at < ?",
                (now, _cutoff_iso(vis)),
            )
            rows = conn.execute(
                "SELECT * FROM wf_queue WHERE status IN ('QUEUED','RETRYING')"
                " AND (not_before IS NULL OR not_before = '' OR not_before <= ?)"
                " ORDER BY created_at ASC LIMIT ?",
                (now, max(limit * 4, limit)),
            ).fetchall()
            running_agent: dict[str, int] = {}
            running_project: dict[str, int] = {}
            try:
                for r in conn.execute(
                    "SELECT agent, project, COUNT(*) AS n FROM wf_queue"
                    " WHERE status = 'RUNNING' GROUP BY agent, project"
                ).fetchall():
                    running_agent[str(r["agent"])] = running_agent.get(str(r["agent"]), 0) + int(r["n"])
                    running_project[str(r["project"])] = running_project.get(str(r["project"]), 0) + int(r["n"])
            except sqlite3.Error:
                pass
            picked = 0
            for row in rows:
                if picked >= limit:
                    break
                agent, project = str(row["agent"]), str(row["project"])
                la = self._limit_for(self._per_agent, agent)
                if la is not None and running_agent.get(agent, 0) >= la:
                    continue
                lp = self._limit_for(self._per_project, project)
                if lp is not None and running_project.get(project, 0) >= lp:
                    continue
                cur = conn.execute(
                    "UPDATE wf_queue SET status = 'RUNNING', worker_id = ?,"
                    " started_at = ?, updated_at = ? WHERE id = ?"
                    " AND status IN ('QUEUED','RETRYING')",
                    (str(worker_id or ""), now, now, str(row["id"])),
                )
                if cur.rowcount:
                    running_agent[agent] = running_agent.get(agent, 0) + 1
                    running_project[project] = running_project.get(project, 0) + 1
                    picked += 1
                    fresh = conn.execute(
                        "SELECT * FROM wf_queue WHERE id = ?", (str(row["id"]),)
                    ).fetchone()
                    claimed.append(self._row_to_dict(fresh))
            try:
                conn.commit()
            except sqlite3.Error:
                pass
        # Touch updated_at outside IMMEDIATE is unnecessary; rows already fresh.
        _ = time.time()
        return claimed

    def ack(self, task_id: str, output: dict[str, Any] | None = None) -> dict[str, Any]:
        """Mark a claimed task COMPLETED with optional output payload."""
        now = _now_iso()
        with self._connect() as conn:
            conn.execute(
                "UPDATE wf_queue SET status = 'COMPLETED', output_json = ?,"
                " finished_at = ?, updated_at = ? WHERE id = ?",
                (json.dumps(dict(output or {}), default=str), now, now, str(task_id)),
            )
            row = conn.execute("SELECT * FROM wf_queue WHERE id = ?", (str(task_id),)).fetchone()
        if row is None:
            raise KeyError(f"unknown queue task: {task_id!r}")
        return self._row_to_dict(row)

    def nack(self, task_id: str, error: str = "") -> dict[str, Any]:
        """Fail a task; RETRYING while attempts remain, else FAILED (DLQ)."""
        now = _now_iso()
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM wf_queue WHERE id = ?", (str(task_id),)).fetchone()
            if row is None:
                raise KeyError(f"unknown queue task: {task_id!r}")
            attempt = int(row["attempt"] or 0) + 1
            max_attempts = max(1, int(row["max_attempts"] or 1))
            status = "RETRYING" if attempt < max_attempts else "FAILED"
            finished = now if status == "FAILED" else str(row["finished_at"] or "")
            conn.execute(
                "UPDATE wf_queue SET status = ?, attempt = ?, error = ?,"
                " worker_id = '', finished_at = ?, updated_at = ? WHERE id = ?",
                (status, attempt, str(error or "")[:2000], finished, now, str(task_id)),
            )
            fresh = conn.execute("SELECT * FROM wf_queue WHERE id = ?", (str(task_id),)).fetchone()
        return self._row_to_dict(fresh)

    def schedule(self, task_id: str, not_before: str) -> dict[str, Any]:
        """Defer a QUEUED/RETRYING task until ``not_before`` (ISO timestamp)."""
        now = _now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE wf_queue SET not_before = ?, updated_at = ? WHERE id = ?"
                " AND status IN ('QUEUED','RETRYING')",
                (str(not_before or ""), now, str(task_id)),
            )
            if not cur.rowcount:
                raise KeyError(f"unknown or inactive queue task: {task_id!r}")
            row = conn.execute("SELECT * FROM wf_queue WHERE id = ?", (str(task_id),)).fetchone()
        return self._row_to_dict(row)

    def dlq(self) -> list[dict[str, Any]]:
        """Dead-letter queue: all FAILED rows, oldest first."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM wf_queue WHERE status = 'FAILED' ORDER BY updated_at ASC"
            ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def pending(self) -> list[dict[str, Any]]:
        """Rows still QUEUED, RETRYING, or RUNNING."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM wf_queue WHERE status IN ('QUEUED','RETRYING','RUNNING')"
                " ORDER BY created_at ASC"
            ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def __len__(self) -> int:
        return len(self.pending())
