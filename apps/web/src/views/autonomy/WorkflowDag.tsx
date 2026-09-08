import { useCallback, useEffect, useState } from "react";
import {
  GenesisApiError,
  cancelWorkflow,
  createWorkflow,
  getDurableWorkflow,
  listWorkflows,
  retryWorkflow,
  startWorkflow,
} from "../../api";
import type { DagTask, DurableWorkflow } from "../../api";

function glyph(status?: string | null): string {
  const s = (status ?? "").toUpperCase();
  if (s === "COMPLETED" || s === "DONE" || s === "SUCCEEDED") return "✓";
  if (s === "RUNNING" || s === "ACTIVE" || s === "IN_PROGRESS") return "●";
  if (s === "FAILED") return "✕";
  return "○";
}

function tone(status?: string | null): string {
  const s = (status ?? "").toUpperCase();
  if (s === "COMPLETED" || s === "DONE" || s === "SUCCEEDED") return "done";
  if (s === "RUNNING" || s === "ACTIVE" || s === "IN_PROGRESS") return "active";
  if (s === "FAILED") return "failed";
  return "";
}

const SAMPLE_TASKS = JSON.stringify(
  [
    { id: "plan", agent: "planner", title: "Plan the change", deps: [] },
    { id: "build", agent: "backend-agent", title: "Implement", deps: ["plan"] },
    { id: "test", agent: "testing-agent", title: "Test", deps: ["build"] },
  ],
  null,
  2,
);

export default function WorkflowDag({ projectId }: { projectId: string }) {
  const [items, setItems] = useState<DurableWorkflow[]>([]);
  const [selected, setSelected] = useState<DurableWorkflow | null>(null);
  const [task, setTask] = useState<DagTask | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showForm, setShowForm] = useState(false);
  const [kind, setKind] = useState("factory");
  const [tasksJson, setTasksJson] = useState(SAMPLE_TASKS);
  const [formError, setFormError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await listWorkflows(projectId);
      setItems(res.items);
      if (res.items.length > 0) {
        const full = await getDurableWorkflow(projectId, res.items[0].id).catch(() => res.items[0]);
        setSelected(full);
      } else {
        setSelected(null);
      }
    } catch (e) {
      setError(e instanceof GenesisApiError ? e.message : "Failed to load workflows.");
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void load();
  }, [load]);

  async function refresh(id: string) {
    const full = await getDurableWorkflow(projectId, id);
    setSelected(full);
    setItems((prev) => prev.map((w) => (w.id === id ? full : w)));
    setTask((prev) => (prev ? full.tasks?.find((t) => t.id === prev.id) ?? null : null));
  }

  async function act(fn: () => Promise<DurableWorkflow>) {
    if (!selected) return;
    setBusy(true);
    setError(null);
    try {
      const out = await fn();
      setSelected(out);
      setItems((prev) => prev.map((w) => (w.id === out.id ? out : w)));
    } catch (e) {
      setError(e instanceof GenesisApiError ? e.message : "Workflow action failed.");
    } finally {
      setBusy(false);
    }
  }

  async function create(e: React.FormEvent) {
    e.preventDefault();
    setFormError(null);
    let tasks: unknown;
    try {
      tasks = JSON.parse(tasksJson) as unknown;
    } catch {
      setFormError("Tasks must be valid JSON (a list of {id, agent, title, deps}).");
      return;
    }
    if (!Array.isArray(tasks) || tasks.length === 0) {
      setFormError("Tasks must be a non-empty list.");
      return;
    }
    setBusy(true);
    try {
      const wf = await createWorkflow(projectId, { kind, tasks: tasks as DagTask[] });
      setItems((prev) => [wf, ...prev]);
      const full = await getDurableWorkflow(projectId, wf.id).catch(() => wf);
      setSelected(full);
      setShowForm(false);
    } catch (err) {
      setFormError(err instanceof GenesisApiError ? err.message : "Create failed.");
    } finally {
      setBusy(false);
    }
  }

  if (loading) {
    return <div className="panel" role="status"><span className="spinner" aria-hidden="true" /> Loading workflows…</div>;
  }

  const levels: string[][] = selected?.levels ?? [];
  const tasksById = new Map((selected?.tasks ?? []).map((t) => [t.id, t]));

  return (
    <div className="grid">
      <section className="panel" aria-label="Durable workflows">
        <div className="panel-head">
          <h2>Workflows · {items.length}</h2>
          <div className="btnrow">
            <button className="btn ghost" onClick={() => setShowForm((v) => !v)} aria-expanded={showForm}>
              {showForm ? "Close" : "New workflow"}
            </button>
            <button className="btn ghost" onClick={() => void load()}>Refresh</button>
          </div>
        </div>
        {error ? <div className="alert" role="alert">{error}</div> : null}
        {showForm ? (
          <form onSubmit={create} aria-label="Create workflow" style={{ border: "1px solid var(--border)", borderRadius: 6, padding: 16, marginBottom: 16, background: "var(--bg-raised)" }}>
            <div className="field">
              <label htmlFor="wf-kind">Kind</label>
              <input id="wf-kind" value={kind} onChange={(e) => setKind(e.target.value)} autoComplete="off" />
            </div>
            <div className="field">
              <label htmlFor="wf-tasks">Tasks (JSON list)</label>
              <textarea id="wf-tasks" value={tasksJson} onChange={(e) => setTasksJson(e.target.value)} rows={8} className="mono" spellCheck={false} />
            </div>
            {formError ? <div className="alert" role="alert">{formError}</div> : null}
            <button className="btn" type="submit" disabled={busy}>{busy ? "Creating…" : "Create workflow"}</button>
          </form>
        ) : null}
        {items.length === 0 ? (
          <div className="state" role="status">No durable workflows yet. Create one to run a task DAG with retries.</div>
        ) : (
          <div className="btnrow" role="listbox" aria-label="Workflows">
            {items.map((w) => (
              <button
                key={w.id}
                role="option"
                aria-selected={selected?.id === w.id}
                className="btn ghost mono"
                style={selected?.id === w.id ? { borderColor: "var(--accent-dim)", color: "var(--accent)" } : undefined}
                onClick={() => {
                  setTask(null);
                  getDurableWorkflow(projectId, w.id).then(setSelected).catch(() => setSelected(w));
                }}
              >
                {w.kind ?? "workflow"} · {w.id.slice(0, 8)} · {w.status ?? "?"}
              </button>
            ))}
          </div>
        )}
      </section>

      {selected ? (
        <div className="grid two">
          <section className="panel" aria-label="Workflow DAG">
            <div className="panel-head">
              <h2>DAG · {selected.id.slice(0, 8)} · {selected.status ?? "unknown"}</h2>
              <div className="btnrow" role="toolbar" aria-label="Workflow controls">
                <button className="btn" disabled={busy} onClick={() => void act(() => startWorkflow(projectId, selected.id))}>Start</button>
                <button className="btn ghost" disabled={busy} onClick={() => void act(() => retryWorkflow(projectId, selected.id, task?.id))}>
                  Retry{task ? ` ${task.id}` : " all"}
                </button>
                <button className="btn danger" disabled={busy} onClick={() => void act(() => cancelWorkflow(projectId, selected.id))}>Cancel</button>
              </div>
            </div>
            {levels.length === 0 ? (
              <div className="state">No level layout — tasks run in dependency order.</div>
            ) : (
              <div style={{ display: "flex", gap: 12, overflowX: "auto" }} role="list" aria-label="DAG levels">
                {levels.map((level, i) => (
                  <div key={i} style={{ minWidth: 168, flex: "0 0 auto" }} role="listitem" aria-label={`Level ${i + 1}`}>
                    <div className="mono" style={{ fontSize: 11, color: "var(--text-faint)", marginBottom: 8 }}>LEVEL {i + 1}</div>
                    <div className="grid" style={{ gap: 8 }}>
                      {(level ?? []).map((tid) => {
                        const t = tasksById.get(tid);
                        const st = t?.status ?? "PENDING";
                        return (
                          <button
                            key={tid}
                            onClick={() => setTask(t ?? { id: tid })}
                            aria-pressed={task?.id === tid}
                            style={{
                              textAlign: "left", cursor: "pointer", background: "var(--panel-2)",
                              border: `1px solid ${task?.id === tid ? "var(--accent-dim)" : "var(--border)"}`,
                              borderRadius: 6, padding: 8, color: "var(--text)", font: "inherit",
                            }}
                          >
                            <span className={`flow-step ${tone(st)}`} style={{ padding: 0, display: "flex", gap: 8, alignItems: "center" }}>
                              <span className="flow-glyph" aria-hidden="true" style={{ width: 22, height: 22, fontSize: 11 }}>{glyph(st)}</span>
                              <span className="mono" style={{ fontSize: 12 }}>{tid}</span>
                            </span>
                            <div style={{ fontSize: 11.5, color: "var(--text-dim)", marginTop: 4 }}>{t?.title ?? t?.agent ?? st}</div>
                          </button>
                        );
                      })}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>

          <section className="panel" aria-label="Task detail">
            <h2>Task detail</h2>
            {!task ? (
              <div className="state">Select a task node to inspect status, attempts, and errors.</div>
            ) : (
              <dl style={{ margin: 0, fontSize: 13, display: "grid", gridTemplateColumns: "auto 1fr", gap: "6px 12px" }}>
                <dt style={{ color: "var(--text-faint)" }}>id</dt><dd className="mono" style={{ margin: 0 }}>{task.id}</dd>
                <dt style={{ color: "var(--text-faint)" }}>agent</dt><dd className="mono" style={{ margin: 0 }}>{task.agent ?? "—"}</dd>
                <dt style={{ color: "var(--text-faint)" }}>title</dt><dd style={{ margin: 0 }}>{task.title ?? "—"}</dd>
                <dt style={{ color: "var(--text-faint)" }}>status</dt><dd style={{ margin: 0 }}><span className="badge">{task.status ?? "PENDING"}</span></dd>
                <dt style={{ color: "var(--text-faint)" }}>deps</dt><dd className="mono" style={{ margin: 0 }}>{(task.deps ?? []).join(", ") || "—"}</dd>
                <dt style={{ color: "var(--text-faint)" }}>attempts</dt><dd className="mono" style={{ margin: 0 }}>{task.attempts ?? "—"}</dd>
                {task.error ? (<><dt style={{ color: "var(--text-faint)" }}>error</dt><dd className="mono" style={{ margin: 0, color: "var(--danger)" }}>{task.error}</dd></>) : null}
              </dl>
            )}
            {task ? (
              <div className="btnrow" style={{ marginTop: 12 }}>
                <button className="btn ghost" disabled={busy} onClick={() => void act(() => retryWorkflow(projectId, selected.id, task.id))}>Retry task</button>
                <button
                  className="btn ghost"
                  onClick={() => {
                    void refresh(selected.id);
                  }}
                >
                  Refresh
                </button>
              </div>
            ) : null}
          </section>
        </div>
      ) : null}
    </div>
  );
}

