"""Priority task queue with deps, timeout, retries, DLQ, cancel."""

from __future__ import annotations

import heapq
import itertools
import time
from dataclasses import dataclass, field
from typing import Any


@dataclass(order=False)
class Task:
    """One queued unit of work."""

    id: str
    agent: str
    payload: dict[str, Any] = field(default_factory=dict)
    priority: int = 0  # lower value = higher priority
    deps: list[str] = field(default_factory=list)
    timeout_s: int = 120
    max_retries: int = 2
    attempts: int = 0
    status: str = "queued"  # queued|running|done|failed|dlq|cancelled
    created_at: float = field(default_factory=time.time)
    error: str = ""


class TaskQueue:
    """In-memory priority queue with dependency gating and a dead-letter queue."""

    def __init__(self) -> None:
        self._tasks: dict[str, Task] = {}
        self._heap: list[tuple[int, int, str]] = []
        self._seq = itertools.count()
        self._done_ids: set[str] = set()

    def enqueue(self, task: Task) -> Task:
        """Add ``task``; raises ValueError on duplicate id."""
        if task.id in self._tasks:
            raise ValueError(f"duplicate task id: {task.id!r}")
        self._tasks[task.id] = task
        heapq.heappush(self._heap, (task.priority, next(self._seq), task.id))
        return task

    def cancel(self, task_id: str) -> bool:
        """Mark a queued task cancelled; returns True when found."""
        task = self._tasks.get(task_id)
        if task is None or task.status not in ("queued",):
            return False
        task.status = "cancelled"
        return True

    def _deps_met(self, task: Task) -> bool:
        return all(d in self._done_ids for d in task.deps)

    def dequeue(self) -> Task | None:
        """Pop the highest-priority ready task (deps met, still queued)."""
        deferred: list[tuple[int, int, str]] = []
        found: Task | None = None
        while self._heap:
            prio, seq, tid = heapq.heappop(self._heap)
            task = self._tasks.get(tid)
            if task is None or task.status != "queued":
                continue
            if not self._deps_met(task):
                deferred.append((prio, seq, tid))
                continue
            task.status = "running"
            found = task
            break
        for item in deferred:
            heapq.heappush(self._heap, item)
        return found

    def ack_done(self, task_id: str) -> None:
        """Mark a running task done; unblocks dependents."""
        task = self._tasks.get(task_id)
        if task is None:
            return
        task.status = "done"
        self._done_ids.add(task_id)

    def ack_fail(self, task_id: str, error: str = "") -> None:
        """Record failure; retry while attempts remain else move to DLQ."""
        task = self._tasks.get(task_id)
        if task is None:
            return
        task.attempts += 1
        task.error = error[:1000]
        if task.attempts <= task.max_retries:
            task.status = "queued"
            heapq.heappush(self._heap, (task.priority, next(self._seq), task.id))
        else:
            task.status = "dlq"

    def dlq(self) -> list[Task]:
        """Return tasks in the dead-letter queue."""
        return [t for t in self._tasks.values() if t.status == "dlq"]

    def pending(self) -> list[Task]:
        """Return tasks still queued or running."""
        return [t for t in self._tasks.values() if t.status in ("queued", "running")]

    def __len__(self) -> int:
        return len(self.pending())
