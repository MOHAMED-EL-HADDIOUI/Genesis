"""Crash-safe durable workflow engine (stdlib only).

Persists workflows + tasks into ``wf_workflows`` / ``wf_tasks`` and executes
ready topological levels. A ``resume()`` on a *new* engine instance against
the same database continues from the last checkpoint without redoing
``COMPLETED`` tasks.

Events (``genesis_api.events``) and ``audit_logs`` rows are best-effort:
any import or SQL failure degrades to a no-op so task execution never
depends on observability plumbing.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

try:
    from packages.workflow.graph import DependencyResolver, TaskGraph  # type: ignore
except Exception:  # sys.path-tolerant: packages/ dir on path (see API main.py)
    from workflow.graph import DependencyResolver, TaskGraph  # type: ignore

Handler = Callable[[dict[str, Any]], dict[str, Any]]

TERMINAL_TASK = ("COMPLETED", "FAILED", "CANCELLED")
RUNNABLE_TASK = ("PENDING", "QUEUED", "RETRYING")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _gen_id() -> str:
    return uuid.uuid4().hex


def _dump(obj: Any) -> str:
    try:
        return json.dumps(obj, default=str, separators=(",", ":"))
    except (TypeError, ValueError):
        return "{}"


def _load(text: Any, default: Any) -> Any:
    if isinstance(text, (dict, list)):
        return text
    if not text:
        return default
    try:
        return json.loads(str(text))
    except (ValueError, TypeError):
        return default


def _emit(project_id: str, event: str, data: dict[str, Any] | None = None) -> None:
    try:
        from genesis_api import events as eventbus  # type: ignore

        eventbus.publish(str(project_id or ""), str(event), dict(data or {}))
    except Exception:
        pass


_SCHEMA = """
CREATE TABLE IF NOT EXISTS wf_workflows (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL,
  project_id TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'factory',
  status TEXT NOT NULL DEFAULT 'PENDING',
  current_task_id TEXT NOT NULL DEFAULT '',
  checkpoint_json TEXT NOT NULL DEFAULT '{}',
  attempt INTEGER NOT NULL DEFAULT 0,
  max_attempts INTEGER NOT NULL DEFAULT 5,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS wf_tasks (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL,
  workflow_id TEXT NOT NULL,
  project_id TEXT NOT NULL,
  parent_task_id TEXT NOT NULL DEFAULT '',
  agent TEXT NOT NULL DEFAULT '',
  title TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'PENDING',
  attempt INTEGER NOT NULL DEFAULT 0,
  max_attempts INTEGER NOT NULL DEFAULT 5,
  timeout_s INTEGER NOT NULL DEFAULT 300,
  worker_id TEXT NOT NULL DEFAULT '',
  input_json TEXT NOT NULL DEFAULT '{}',
  output_json TEXT NOT NULL DEFAULT '{}',
  error_json TEXT NOT NULL DEFAULT '{}',
  checkpoint_json TEXT NOT NULL DEFAULT '{}',
  not_before TEXT NOT NULL DEFAULT '',
  started_at TEXT NOT NULL DEFAULT '',
  finished_at TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
"""


def _default_handler(task: dict[str, Any]) -> dict[str, Any]:
    return {}


class WorkflowEngine:
    """Durable engine. ``db`` may be a path, connection, factory, or module.

    Accepted ``db`` shapes (first match wins):
      - ``None``: use ``genesis_api.db.get_db`` when importable, else a
        private in-memory database;
      - module with ``get_db`` (e.g. ``genesis_api.db``);
      - ``sqlite3.Connection`` (shared; never closed by the engine);
      - callable returning a connection (conn factory);
      - path-like string (a connection is opened per operation).
    """

    def __init__(
        self,
        db: Any = None,
        handler: Handler | None = None,
        worker_id: str = "engine",
    ) -> None:
        self._db = db
        self._dbmod: Any = None
        self._mem_conn: sqlite3.Connection | None = None
        if db is None:
            try:
                from genesis_api import db as dbmod  # type: ignore

                if hasattr(dbmod, "get_db"):
                    self._dbmod = dbmod
                else:
                    raise ImportError("no get_db")
            except Exception:
                self._mem_conn = sqlite3.connect(":memory:", check_same_thread=False)
                self._mem_conn.row_factory = sqlite3.Row
        elif hasattr(db, "get_db") and not isinstance(db, (str, Path)):
            self._dbmod = db
        self._handler: Handler = handler or _default_handler
        self._worker_id = str(worker_id or "engine")
        try:
            self._ensure_schema()
        except Exception:
            pass

    # -- connections ------------------------------------------------------

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        if self._dbmod is not None:
            with self._dbmod.get_db() as conn:
                yield conn
            return
        if self._mem_conn is not None:
            yield self._mem_conn
            try:
                self._mem_conn.commit()
            except sqlite3.Error:
                pass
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
            conn.execute("PRAGMA foreign_keys=ON;")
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

    # -- row helpers ---------------------------------------------------------

    @staticmethod
    def _task_out(row: Any) -> dict[str, Any]:
        try:
            d = {k: row[k] for k in row.keys()}
        except AttributeError:
            d = dict(row)
        d["input"] = _load(d.get("input_json"), {})
        d["output"] = _load(d.get("output_json"), {})
        d["error"] = _load(d.get("error_json"), {})
        d["checkpoint"] = _load(d.get("checkpoint_json"), {})
        deps = d["input"].get("deps") if isinstance(d.get("input"), dict) else None
        d["deps"] = list(deps) if isinstance(deps, list) else []
        return d

    @staticmethod
    def _wf_out(row: Any) -> dict[str, Any]:
        try:
            d = {k: row[k] for k in row.keys()}
        except AttributeError:
            d = dict(row)
        d["checkpoint"] = _load(d.get("checkpoint_json"), {})
        return d

    def _audit(self, conn: sqlite3.Connection, org_id: str, action: str,
               entity_id: str, meta: dict[str, Any] | None = None) -> None:
        try:
            conn.execute(
                "INSERT INTO audit_logs(id, org_id, actor_id, action, entity,"
                " entity_id, meta_json, request_id, created_at)"
                " VALUES (?, ?, 'workflow-engine', ?, 'workflow', ?, ?, '', ?)",
                (_gen_id(), str(org_id or ""), str(action), str(entity_id),
                 _dump(meta or {}), _now_iso()),
            )
        except Exception:
            pass

    def _is_graph_like(self, obj: Any) -> bool:
        return all(callable(getattr(obj, m, None))
                   for m in ("task_ids", "levels", "get", "deps_map"))

    def _coerce_graph(self, graph: Any) -> TaskGraph:
        if self._is_graph_like(graph):
            # Duck-typed: accepts TaskGraph from either import path
            # (``packages.workflow.graph`` vs ``workflow.graph``); ordered
            # copy preserves unknown-dep/cycle errors for levels() to raise.
            g = TaskGraph()
            try:
                tids = list(graph.task_ids())
            except Exception:
                raise ValueError("graph task_ids() unreadable")
            for tid in tids:
                try:
                    spec = graph.get(tid)
                except Exception:
                    spec = None
                try:
                    deps = list(spec.deps) if spec is not None else []
                except Exception:
                    try:
                        deps = list(dict(graph.deps_map()).get(str(tid)) or [])
                    except Exception:
                        deps = []
                g.add_task(
                    str(tid),
                    agent=str(getattr(spec, "agent", "") or ""),
                    title=str(getattr(spec, "title", "") or tid),
                    deps=[str(d) for d in deps],
                    max_attempts=getattr(spec, "max_attempts", 5),
                    timeout_s=getattr(spec, "timeout_s", 300),
                )
            g.levels()  # validates; raises ValueError on cycle/unknown dep
            return g
        g = TaskGraph()
        items: list[dict[str, Any]] = []
        if isinstance(graph, dict):
            items = list(graph.get("tasks") or [])
        elif isinstance(graph, (list, tuple)):
            items = list(graph)
        else:
            raise ValueError("graph must be a TaskGraph, task list, or {'tasks': [...]}")
        for i, spec in enumerate(items):
            if not isinstance(spec, dict):
                raise ValueError(f"task #{i} must be a mapping")
            tid = str(spec.get("id") or spec.get("task_id") or f"task-{i + 1}")
            g.add_task(
                tid,
                agent=str(spec.get("agent") or ""),
                title=str(spec.get("title") or tid),
                deps=[str(d) for d in (spec.get("deps") or [])],
                max_attempts=spec.get("max_attempts", 5),
                timeout_s=spec.get("timeout_s", 300),
            )
        return g

    def _load_all(self, conn: sqlite3.Connection,
                  workflow_id: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        row = conn.execute("SELECT * FROM wf_workflows WHERE id = ?",
                           (str(workflow_id),)).fetchone()
        if row is None:
            raise KeyError(f"unknown workflow: {workflow_id!r}")
        wf = self._wf_out(row)
        rows = conn.execute(
            "SELECT * FROM wf_tasks WHERE workflow_id = ? ORDER BY created_at ASC",
            (str(workflow_id),),
        ).fetchall()
        return wf, [self._task_out(r) for r in rows]

    def _persist_checkpoint(self, conn: sqlite3.Connection, wf: dict[str, Any],
                            tasks: list[dict[str, Any]],
                            levels: list[list[str]]) -> dict[str, Any]:
        completed = [t["id"] for t in tasks if t["status"] == "COMPLETED"]
        checkpoint = {
            "levels": levels,
            "parallelism": [len(lv) for lv in levels],
            "completed": completed,
            "attempts": {t["id"]: int(t.get("attempt") or 0) for t in tasks},
            "statuses": {t["id"]: t["status"] for t in tasks},
            "updated_at": _now_iso(),
        }
        conn.execute(
            "UPDATE wf_workflows SET checkpoint_json = ?, updated_at = ? WHERE id = ?",
            (_dump(checkpoint), _now_iso(), wf["id"]),
        )
        wf["checkpoint"] = checkpoint
        return checkpoint

    # -- lifecycle -------------------------------------------------------------

    def create(self, project_id: str, org_id: str, graph: Any,
               kind: str = "factory") -> dict[str, Any]:
        """Validate + persist a workflow (status PENDING) with PENDING tasks."""
        g = self._coerce_graph(graph)
        levels = g.levels()  # raises ValueError on cycle / unknown dep
        deps_map = g.deps_map()
        now = _now_iso()
        wid = _gen_id()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO wf_workflows(id, org_id, project_id, kind, status,"
                " current_task_id, checkpoint_json, attempt, max_attempts,"
                " created_at, updated_at) VALUES (?, ?, ?, ?, 'PENDING', '', ?, 0, 5, ?, ?)",
                (wid, str(org_id or ""), str(project_id),
                 str(kind or "factory"),
                 _dump({"levels": levels,
                        "parallelism": [len(lv) for lv in levels],
                        "completed": [], "deps": deps_map}),
                 now, now),
            )
            for tid in g.task_ids():
                spec = g.get(tid)
                assert spec is not None
                conn.execute(
                    "INSERT INTO wf_tasks(id, org_id, workflow_id, project_id,"
                    " parent_task_id, agent, title, status, attempt, max_attempts,"
                    " timeout_s, worker_id, input_json, output_json, error_json,"
                    " checkpoint_json, not_before, started_at, finished_at,"
                    " created_at, updated_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, 'PENDING', 0, ?, ?, '',"
                    " ?, '{}', '{}', '{}', '', '', '', ?, ?)",
                    (spec.id, str(org_id or ""), wid, str(project_id),
                     spec.deps[0] if spec.deps else "",
                     spec.agent[:120], (spec.title or spec.id)[:300],
                     spec.max_attempts, spec.timeout_s,
                     _dump({"deps": spec.deps}), now, now),
                )
            self._audit(conn, str(org_id or ""), "workflow.create", wid,
                        {"kind": str(kind or "factory"), "tasks": len(g.task_ids())})
        _emit(str(project_id), "workflow.created",
              {"workflow_id": wid, "kind": str(kind or "factory")})
        return self.get(wid)

    def get(self, workflow_id: str) -> dict[str, Any]:
        """Fetch a workflow with tasks + topological levels."""
        with self._connect() as conn:
            wf, tasks = self._load_all(conn, workflow_id)
        deps_map = {t["id"]: list(t.get("deps") or []) for t in tasks}
        try:
            g = TaskGraph()
            for t in tasks:
                g.add_task(t["id"], deps=[d for d in (t.get("deps") or [])
                                          if d in deps_map])
            levels = g.levels()
        except ValueError:
            levels = wf.get("checkpoint", {}).get("levels", [])
        out = dict(wf)
        out["tasks"] = tasks
        out["levels"] = levels
        return out

    def _run_task(self, conn: sqlite3.Connection, wf: dict[str, Any],
                  task: dict[str, Any], handler: Handler) -> str:
        now = _now_iso()
        attempt = int(task.get("attempt") or 0) + 1
        conn.execute(
            "UPDATE wf_tasks SET status = 'RUNNING', attempt = ?, worker_id = ?,"
            " started_at = ?, updated_at = ? WHERE id = ?",
            (attempt, self._worker_id, now, now, task["id"]),
        )
        conn.execute(
            "UPDATE wf_workflows SET current_task_id = ?, updated_at = ? WHERE id = ?",
            (task["id"], now, wf["id"]),
        )
        call: dict[str, Any] = {
            "id": task["id"], "workflow_id": wf["id"],
            "project_id": task.get("project_id", wf.get("project_id", "")),
            "org_id": task.get("org_id", wf.get("org_id", "")),
            "agent": task.get("agent", ""), "title": task.get("title", ""),
            "attempt": attempt, "max_attempts": int(task.get("max_attempts") or 5),
            "timeout_s": int(task.get("timeout_s") or 300),
            "input": task.get("input", {}), "deps": list(task.get("deps") or []),
        }
        try:
            output = handler(call) or {}
            if not isinstance(output, dict):
                output = {"result": output}
        except Exception as exc:
            max_attempts = max(1, int(task.get("max_attempts") or 5))
            status = "RETRYING" if attempt < max_attempts else "FAILED"
            finished = _now_iso() if status == "FAILED" else ""
            conn.execute(
                "UPDATE wf_tasks SET status = ?, error_json = ?, finished_at = ?,"
                " checkpoint_json = ?, updated_at = ? WHERE id = ?",
                (status, _dump({"error": f"{type(exc).__name__}: {exc}"[:2000],
                                        "attempt": attempt}),
                 finished, _dump({"failed_at": _now_iso(), "attempt": attempt}),
                 _now_iso(), task["id"]),
            )
            self._audit(conn, str(wf.get("org_id") or ""), "workflow.task_failed",
                        str(wf["id"]), {"task_id": task["id"], "attempt": attempt,
                                        "status": status})
            _emit(str(wf.get("project_id") or ""), "workflow.task_failed",
                  {"workflow_id": str(wf["id"]), "task_id": task["id"],
                   "attempt": attempt, "status": status})
            return status
        if output.get("approval_required"):
            conn.execute(
                "UPDATE wf_tasks SET status = 'APPROVAL_REQUIRED', output_json = ?,"
                " checkpoint_json = ?, updated_at = ? WHERE id = ?",
                (_dump(output), _dump({"awaiting_approval_at": _now_iso()}),
                 _now_iso(), task["id"]),
            )
            _emit(str(wf.get("project_id") or ""), "workflow.task_approval",
                  {"workflow_id": str(wf["id"]), "task_id": task["id"]})
            return "APPROVAL_REQUIRED"
        conn.execute(
            "UPDATE wf_tasks SET status = 'COMPLETED', output_json = ?,"
            " error_json = '{}', finished_at = ?, updated_at = ? WHERE id = ?",
            (_dump(output), _now_iso(), _now_iso(), task["id"]),
        )
        _emit(str(wf.get("project_id") or ""), "workflow.task_completed",
              {"workflow_id": str(wf["id"]), "task_id": task["id"], "attempt": attempt})
        return "COMPLETED"

    def _execute(self, workflow_id: str, handler: Handler | None) -> dict[str, Any]:
        fn = handler or self._handler
        with self._connect() as conn:
            wf, tasks = self._load_all(conn, workflow_id)
            if wf.get("status") in ("CANCELLED", "COMPLETED"):
                out = dict(wf)
                out["tasks"] = tasks
                try:
                    g0 = TaskGraph()
                    ids = {t["id"] for t in tasks}
                    for t in tasks:
                        g0.add_task(t["id"], deps=[d for d in (t.get("deps") or []) if d in ids])
                    out["levels"] = g0.levels()
                except ValueError:
                    out["levels"] = wf.get("checkpoint", {}).get("levels", [])
                return out
            by_id = {t["id"]: t for t in tasks}
            ids = set(by_id)
            graph = TaskGraph()
            for t in tasks:
                graph.add_task(t["id"], deps=[d for d in (t.get("deps") or []) if d in ids])
            levels = graph.levels()
            if wf.get("status") in ("PENDING", "FAILED", "WAITING"):
                wf["status"] = "RUNNING"
                conn.execute("UPDATE wf_workflows SET status = 'RUNNING', updated_at = ?"
                             " WHERE id = ?", (_now_iso(), wf["id"]))
            completed = {tid for tid, t in by_id.items() if t["status"] == "COMPLETED"}
            resolver = DependencyResolver({t["id"]: [d for d in (t.get("deps") or [])
                                                     if d in ids] for t in tasks})
            for level in levels:
                for tid in level:
                    task = by_id.get(tid)
                    if task is None:
                        continue
                    if task["status"] in ("COMPLETED", "CANCELLED", "FAILED",
                                          "APPROVAL_REQUIRED"):
                        continue
                    if any(d not in completed for d in (task.get("deps") or [])):
                        continue
                    if task["status"] not in RUNNABLE_TASK:
                        continue
                    status = self._run_task(conn, wf, task, fn)
                    task["status"] = status
                    task["attempt"] = int(task.get("attempt") or 0) + 1
                    if status == "COMPLETED":
                        completed.add(tid)
                self._persist_checkpoint(conn, wf,
                                           [by_id[x["id"]] for x in tasks], levels)
            _ = resolver.ready(completed)
            statuses = [by_id[t["id"]]["status"] for t in tasks]
            if statuses and all(s == "COMPLETED" for s in statuses):
                final = "COMPLETED"
            elif any(s == "FAILED" for s in statuses):
                final = "FAILED"
            elif any(s == "APPROVAL_REQUIRED" for s in statuses) and not any(
                    s in ("RUNNING", "QUEUED", "PENDING", "RETRYING") for s in statuses):
                final = "WAITING"
            elif wf.get("status") == "PENDING" and not tasks:
                final = "COMPLETED"
            else:
                final = "RUNNING"
            self._persist_checkpoint(conn, wf,
                                       [by_id[x["id"]] for x in tasks], levels)
            conn.execute("UPDATE wf_workflows SET status = ?, updated_at = ? WHERE id = ?",
                         (final, _now_iso(), wf["id"]))
            wf["status"] = final
            self._audit(conn, str(wf.get("org_id") or ""), "workflow.execute",
                        str(wf["id"]), {"status": final})
            final_tasks = [dict(by_id[x["id"]]) for x in tasks]
        _emit(str(wf.get("project_id") or ""), "workflow.executed",
              {"workflow_id": str(wf["id"]), "status": wf["status"]})
        out = dict(wf)
        out["tasks"] = final_tasks
        out["levels"] = levels
        return out

    # -- public operations -----------------------------------------------------

    def start(self, workflow_id: str, handler: Handler | None = None) -> dict[str, Any]:
        """Start (or fast-forward) a workflow to completion of runnable tasks."""
        return self._execute(workflow_id, handler)

    def resume(self, workflow_id: str, handler: Handler | None = None) -> dict[str, Any]:
        """Resume after a restart: skips COMPLETED, runs PENDING/QUEUED/RETRYING."""
        return self._execute(workflow_id, handler)

    def retry_task(self, workflow_id: str, task_id: str | None = None,
                   handler: Handler | None = None) -> dict[str, Any]:
        """Reset FAILED/RETRYING tasks (one or all) to QUEUED and re-execute."""
        with self._connect() as conn:
            wf, tasks = self._load_all(conn, workflow_id)
            targets = [t for t in tasks
                       if (task_id is None or t["id"] == str(task_id))
                       and t["status"] in ("FAILED", "RETRYING")]
            if task_id is not None and not targets:
                # Allow retrying a single task that is stuck but runnable-adjacent.
                one = next((t for t in tasks if t["id"] == str(task_id)), None)
                if one is None:
                    raise KeyError(f"unknown task: {task_id!r}")
                if one["status"] not in ("FAILED", "RETRYING", "CANCELLED"):
                    out = dict(wf)
                    out["tasks"] = tasks
                    return out
                targets = [one]
            for t in targets:
                conn.execute(
                    "UPDATE wf_tasks SET status = 'QUEUED', attempt = 0,"
                    " error_json = '{}', finished_at = '', worker_id = '',"
                    " updated_at = ? WHERE id = ?",
                    (_now_iso(), t["id"]),
                )
            if targets and wf.get("status") in ("FAILED", "CANCELLED", "COMPLETED", "WAITING"):
                conn.execute("UPDATE wf_workflows SET status = 'RUNNING', updated_at = ?"
                             " WHERE id = ?", (_now_iso(), wf["id"]))
            self._audit(conn, str(wf.get("org_id") or ""), "workflow.retry",
                        str(wf["id"]), {"task_id": task_id or "all",
                                        "count": len(targets)})
        _emit(str(wf.get("project_id") or ""), "workflow.retried",
              {"workflow_id": str(wf["id"]), "task_id": task_id or "all"})
        if targets:
            return self._execute(workflow_id, handler)
        return self.get(workflow_id)

    def cancel(self, workflow_id: str) -> dict[str, Any]:
        """Cancel a workflow; non-terminal tasks become CANCELLED."""
        with self._connect() as conn:
            wf, tasks = self._load_all(conn, workflow_id)
            conn.execute("UPDATE wf_workflows SET status = 'CANCELLED', updated_at = ?"
                         " WHERE id = ?", (_now_iso(), wf["id"]))
            conn.execute(
                "UPDATE wf_tasks SET status = 'CANCELLED', finished_at = ?,"
                " updated_at = ? WHERE workflow_id = ?"
                " AND status NOT IN ('COMPLETED','FAILED')",
                (_now_iso(), _now_iso(), wf["id"]),
            )
            self._audit(conn, str(wf.get("org_id") or ""), "workflow.cancel",
                        str(wf["id"]), {})
        _emit(str(wf.get("project_id") or ""), "workflow.cancelled",
              {"workflow_id": str(wf["id"])})
        return self.get(workflow_id)

    def approve(self, workflow_id: str, task_id: str) -> dict[str, Any]:
        """Move an APPROVAL_REQUIRED task back to QUEUED."""
        with self._connect() as conn:
            wf, tasks = self._load_all(conn, workflow_id)
            task = next((t for t in tasks if t["id"] == str(task_id)), None)
            if task is None:
                raise KeyError(f"unknown task: {task_id!r}")
            if task["status"] != "APPROVAL_REQUIRED":
                out = dict(wf)
                out["tasks"] = tasks
                return out
            conn.execute("UPDATE wf_tasks SET status = 'QUEUED', updated_at = ?"
                         " WHERE id = ?", (_now_iso(), task["id"]))
            if wf.get("status") == "WAITING":
                conn.execute("UPDATE wf_workflows SET status = 'RUNNING', updated_at = ?"
                             " WHERE id = ?", (_now_iso(), wf["id"]))
            self._audit(conn, str(wf.get("org_id") or ""), "workflow.approve",
                        str(wf["id"]), {"task_id": str(task_id)})
        _emit(str(wf.get("project_id") or ""), "workflow.approved",
              {"workflow_id": str(wf["id"]), "task_id": str(task_id)})
        return self.get(workflow_id)

    def dlq(self, workflow_id: str) -> list[dict[str, Any]]:
        """Dead-letter tasks: FAILED rows of this workflow."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM wf_tasks WHERE workflow_id = ? AND status = 'FAILED'"
                " ORDER BY updated_at ASC", (str(workflow_id),)
            ).fetchall()
        return [self._task_out(r) for r in rows]
