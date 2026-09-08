import { useCallback, useEffect, useState } from "react";
import { GenesisApiError, createProject, listProjects } from "../api";
import type { Project } from "../api";
import StatusDot from "../components/StatusDot";
import { CreateProjectForm } from "../components/Forms";

export default function Projects({ onOpenProject }: { onOpenProject: (id: string) => void }) {
  const [items, setItems] = useState<Project[]>([]);
  const [page, setPage] = useState(1);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);
  const [showForm, setShowForm] = useState(false);
  const perPage = 12;

  const load = useCallback(async (p: number) => {
    setLoading(true);
    setError(null);
    try {
      const res = await listProjects(p, perPage);
      setItems(res.data);
      setTotal(res.pagination.total);
      setPage(p);
    } catch (e) {
      setError(e instanceof GenesisApiError ? e.message : "Failed to load projects.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load(1);
  }, [load]);

  async function handleCreate(input: { name: string; description: string; repo_url: string; branch: string }) {
    setCreating(true);
    setCreateError(null);
    try {
      const created = await createProject({
        name: input.name,
        description: input.description || undefined,
        repo_url: input.repo_url || undefined,
        branch: input.branch || undefined,
      });
      setShowForm(false);
      onOpenProject(created.id);
    } catch (e) {
      setCreateError(e instanceof GenesisApiError ? e.message : "Create failed.");
    } finally {
      setCreating(false);
    }
  }

  const pages = Math.max(1, Math.ceil(total / perPage));

  return (
    <div className="grid">
      <section className="panel" aria-label="Projects">
        <div className="panel-head">
          <h2>Projects · {total}</h2>
          <button className="btn" onClick={() => setShowForm((v) => !v)} aria-expanded={showForm}>
            {showForm ? "Close" : "New project"}
          </button>
        </div>

        {showForm ? (
          <div style={{ border: "1px solid var(--border)", borderRadius: 6, padding: 16, marginBottom: 16, background: "var(--bg-raised)" }}>
            <CreateProjectForm onSubmit={handleCreate} busy={creating} error={createError} />
          </div>
        ) : null}

        {loading ? (
          <div className="state" role="status"><span className="spinner" aria-hidden="true" /> Loading projects…</div>
        ) : error ? (
          <div>
            <div className="alert" role="alert">{error}</div>
            <button className="btn ghost" onClick={() => void load(page)}>Retry</button>
          </div>
        ) : items.length === 0 ? (
          <div className="state" role="status">No projects yet — e.g. “driver-drowsiness API”, “invoice-parser worker”, “fleet-telemetry dashboard”.</div>
        ) : (
          <table className="tbl">
            <thead>
              <tr><th scope="col">Project</th><th scope="col">State</th><th scope="col">Branch</th><th scope="col">Updated</th></tr>
            </thead>
            <tbody>
              {items.map((p) => (
                <tr key={p.id}>
                  <td>
                    <button className="linklike" onClick={() => onOpenProject(p.id)}><strong>{p.name}</strong></button>
                    <div style={{ fontSize: 12, color: "var(--text-dim)" }}>{p.description ?? "—"}</div>
                  </td>
                  <td><StatusDot state={p.state} /></td>
                  <td className="mono" style={{ fontSize: 12 }}>{p.branch ?? "main"}</td>
                  <td className="mono" style={{ fontSize: 12 }}>{new Date(p.updated_at).toLocaleString()}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}

        {pages > 1 ? (
          <div className="btnrow" style={{ marginTop: 12 }} role="navigation" aria-label="Pagination">
            <button className="btn ghost" disabled={page <= 1} onClick={() => void load(page - 1)}>← Prev</button>
            <span className="mono" style={{ fontSize: 12, color: "var(--text-dim)", alignSelf: "center" }}>page {page} / {pages}</span>
            <button className="btn ghost" disabled={page >= pages} onClick={() => void load(page + 1)}>Next →</button>
          </div>
        ) : null}
      </section>
    </div>
  );
}
