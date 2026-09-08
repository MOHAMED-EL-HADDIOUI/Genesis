"""Task DAG: definition, topological parallel levels, readiness queries.

Stdlib only. A :class:`TaskGraph` is an in-memory DAG; the durable engine
(``workflow.engine``) persists the same shape into ``wf_workflows`` /
``wf_tasks`` rows.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class TaskDef:
    """One node of the workflow DAG."""

    id: str
    agent: str = ""
    title: str = ""
    deps: list[str] = field(default_factory=list)
    max_attempts: int = 5
    timeout_s: int = 300


class TaskGraph:
    """Directed-acyclic graph of tasks with parallel-level computation."""

    def __init__(self) -> None:
        self._tasks: dict[str, TaskDef] = {}

    def add_task(
        self,
        id: str,
        agent: str = "",
        title: str = "",
        deps: list[str] | None = None,
        max_attempts: int = 5,
        timeout_s: int = 300,
    ) -> TaskDef:
        """Add a task node; raises ValueError on duplicate id or bad input."""
        tid = str(id or "").strip()
        if not tid:
            raise ValueError("task id is required")
        if tid in self._tasks:
            raise ValueError(f"duplicate task id: {tid!r}")
        try:
            max_attempts = max(1, int(max_attempts))
        except (TypeError, ValueError):
            max_attempts = 5
        try:
            timeout_s = max(1, int(timeout_s))
        except (TypeError, ValueError):
            timeout_s = 300
        dep_list = [str(d) for d in (deps or []) if str(d)]
        if tid in dep_list:
            raise ValueError(f"task {tid!r} cannot depend on itself")
        spec = TaskDef(id=tid, agent=str(agent or ""), title=str(title or tid),
                       deps=dep_list, max_attempts=max_attempts, timeout_s=timeout_s)
        self._tasks[tid] = spec
        return spec

    def __len__(self) -> int:
        return len(self._tasks)

    def __contains__(self, task_id: str) -> bool:
        return str(task_id) in self._tasks

    def task_ids(self) -> list[str]:
        """Task ids in insertion order."""
        return list(self._tasks)

    def get(self, task_id: str) -> TaskDef | None:
        """Return the task spec, or None when unknown."""
        return self._tasks.get(str(task_id))

    def deps_of(self, task_id: str) -> list[str]:
        """Dependencies of ``task_id`` (empty list when unknown)."""
        spec = self._tasks.get(str(task_id))
        return list(spec.deps) if spec else []

    def deps_map(self) -> dict[str, list[str]]:
        """Mapping of task id -> dependency ids."""
        return {tid: list(spec.deps) for tid, spec in self._tasks.items()}

    def levels(self) -> list[list[str]]:
        """Topological parallel levels (Kahn's algorithm, insertion-ordered).

        Tasks in the same level have all dependencies satisfied by earlier
        levels and may run in parallel. Raises ValueError on unknown deps
        or dependency cycles.
        """
        for tid, spec in self._tasks.items():
            for dep in spec.deps:
                if dep not in self._tasks:
                    raise ValueError(f"task {tid!r} depends on unknown task {dep!r}")
        remaining: dict[str, set[str]] = {
            tid: set(spec.deps) for tid, spec in self._tasks.items()
        }
        done: set[str] = set()
        out: list[list[str]] = []
        while remaining:
            ready = [tid for tid in self._tasks if tid in remaining
                     and remaining[tid] <= done]
            if not ready:
                cycled = sorted(remaining)
                raise ValueError(f"dependency cycle detected among: {cycled}")
            out.append(ready)
            for tid in ready:
                done.add(tid)
                del remaining[tid]
        return out


class DependencyResolver:
    """Readiness queries over a static dependency map."""

    def __init__(self, deps: dict[str, list[str]] | TaskGraph) -> None:
        if callable(getattr(deps, "deps_map", None)) and not isinstance(deps, dict):
            deps = deps.deps_map()  # duck-typed: any import path's TaskGraph
        self._deps: dict[str, list[str]] = {
            str(tid): [str(d) for d in (ds or [])] for tid, ds in dict(deps).items()
        }

    def ready(self, completed_ids) -> list[str]:
        """Ids whose deps are all in ``completed_ids`` and that are not done."""
        done = {str(c) for c in (completed_ids or [])}
        return [tid for tid, ds in self._deps.items()
                if tid not in done and all(d in done for d in ds)]

    def blocked(self, completed_ids) -> list[str]:
        """Ids still waiting on at least one incomplete dependency."""
        done = {str(c) for c in (completed_ids or [])}
        return [tid for tid, ds in self._deps.items()
                if tid not in done and any(d not in done for d in ds)]
