import { useCallback, useEffect, useState } from "react";
import {
  GenesisApiError,
  createIncident,
  incidentFromDeployment,
  listIncidents,
  resolveIncident,
} from "../../api";
import type { Incident } from "../../api";

export default function Incidents({ projectId }: { projectId: string }) {
  const [items, setItems] = useState<Incident[]>([]);
  const [selected, setSelected] = useState<Incident | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [title, setTitle] = useState("");
  const [severity, setSeverity] = useState("medium");
  const [deploymentId, setDeploymentId] = useState("");
  const [diagnosis, setDiagnosis] = useState("");
  const [resolution, setResolution] = useState("");
  const [formError, setFormError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await listIncidents(projectId);
      setItems(res.items);
      setSelected((prev) => (prev ? res.items.find((i) => i.id === prev.id) ?? null : null));
    } catch (e) {
      setError(e instanceof GenesisApiError ? e.message : "Failed to load incidents.");
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void load();
  }, [load]);

  async function create(e: React.FormEvent) {
    e.preventDefault();
    if (title.trim().length < 2) {
      setFormError("Title is required.");
      return;
    }
    setBusy(true);
    setFormError(null);
    try {
      const inc = deploymentId.trim()
        ? await incidentFromDeployment(projectId, deploymentId.trim())
        : await createIncident(projectId, { title: title.trim(), severity });
      setItems((prev) => [inc, ...prev]);
      setSelected(inc);
      setTitle("");
      setDeploymentId("");
    } catch (err) {
      setFormError(err instanceof GenesisApiError ? err.message : "Create failed.");
    } finally {
      setBusy(false);
    }
  }

  async function resolve(e: React.FormEvent) {
    e.preventDefault();
    if (!selected) return;
    setBusy(true);
    setError(null);
    try {
      const out = await resolveIncident(projectId, selected.id, { diagnosis, resolution });
      setItems((prev) => prev.map((x) => (x.id === out.id ? out : x)));
      setSelected(out);
      setDiagnosis("");
      setResolution("");
    } catch (err) {
      setError(err instanceof GenesisApiError ? err.message : "Resolve failed.");
    } finally {
      setBusy(false);
    }
  }

  if (loading) {
    return <div className="panel" role="status"><span className="spinner" aria-hidden="true" /> Loading incidents…</div>;
  }

  return (
    <div className="grid two">
      <section className="panel" aria-label="Incidents">
        <div className="panel-head">
          <h2>Incidents · {items.length}</h2>
          <button className="btn ghost" onClick={() => void load()}>Refresh</button>
        </div>
        {error ? <div className="alert" role="alert">{error}</div> : null}
        <form onSubmit={create} aria-label="Open incident" style={{ border: "1px solid var(--border)", borderRadius: 6, padding: 12, marginBottom: 12, background: "var(--bg-raised)" }}>
          <div className="field">
            <label htmlFor="inc-title">Title</label>
            <input id="inc-title" value={title} onChange={(e) => setTitle(e.target.value)} autoComplete="off" placeholder="Staging deploy failed health check" />
          </div>
          <div className="grid two">
            <div className="field">
              <label htmlFor="inc-sev">Severity</label>
              <select id="inc-sev" value={severity} onChange={(e) => setSeverity(e.target.value)}>
                <option value="low">low</option>
                <option value="medium">medium</option>
                <option value="high">high</option>
                <option value="critical">critical</option>
              </select>
            </div>
            <div className="field">
              <label htmlFor="inc-dep">From deployment (optional)</label>
              <input id="inc-dep" value={deploymentId} onChange={(e) => setDeploymentId(e.target.value)} autoComplete="off" placeholder="deployment id" className="mono" />
            </div>
          </div>
          {formError ? <div className="alert" role="alert">{formError}</div> : null}
          <button className="btn" type="submit" disabled={busy}>{busy ? "Opening…" : "Open incident"}</button>
        </form>
        {items.length === 0 ? (
          <div className="state" role="status">No incidents. Failed deployments can open one automatically.</div>
        ) : (
          <ul style={{ listStyle: "none", margin: 0, padding: 0 }}>
            {items.map((i) => (
              <li key={i.id}>
                <button
                  onClick={() => setSelected(i)}
                  aria-pressed={selected?.id === i.id}
                  style={{
                    display: "flex", gap: 10, width: "100%", textAlign: "left", cursor: "pointer",
                    background: selected?.id === i.id ? "#0f2b28" : "transparent",
                    border: "1px solid var(--border-soft)", borderRadius: 6, padding: 10, marginBottom: 8,
                    color: "var(--text)", font: "inherit",
                  }}
                >
                  <span className={i.severity === "critical" || i.severity === "high" ? "badge red" : i.severity === "medium" ? "badge amber" : "badge"}>{i.severity}</span>
                  <span>
                    <span style={{ fontSize: 13 }}>{i.title}</span>
                    <br />
                    <span className="mono" style={{ fontSize: 11, color: "var(--text-faint)" }}>
                      {i.id.slice(0, 8)} · {i.status} · {i.created_at ? new Date(i.created_at).toLocaleString() : "—"}
                    </span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="panel" aria-label="Incident detail">
        <h2>Detail + resolve</h2>
        {!selected ? (
          <div className="state">Select an incident to see evidence and resolve it.</div>
        ) : (
          <div>
            <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap", marginBottom: 8 }}>
              <span className={selected.status === "resolved" ? "badge green" : "badge amber"}>{selected.status}</span>
              <strong>{selected.title}</strong>
            </div>
            <ol className="mono" style={{ fontSize: 12, color: "var(--text-dim)", margin: "0 0 12px 0", paddingLeft: 18, lineHeight: 1.8 }}>
              <li>opened · {selected.created_at ? new Date(selected.created_at).toLocaleString() : "—"}</li>
              {selected.evidence ? <li>evidence · {selected.evidence.slice(0, 200)}</li> : null}
              {selected.diagnosis ? <li>diagnosis · {selected.diagnosis.slice(0, 200)}</li> : null}
              {selected.resolution ? <li>resolution · {selected.resolution.slice(0, 200)}</li> : null}
              {selected.resolved_at ? <li>resolved · {new Date(selected.resolved_at).toLocaleString()}</li> : null}
            </ol>
            {selected.status !== "resolved" ? (
              <form onSubmit={resolve} aria-label="Resolve incident">
                <div className="field">
                  <label htmlFor="inc-diag">Diagnosis</label>
                  <textarea id="inc-diag" value={diagnosis} onChange={(e) => setDiagnosis(e.target.value)} rows={2} />
                </div>
                <div className="field">
                  <label htmlFor="inc-res">Resolution</label>
                  <textarea id="inc-res" value={resolution} onChange={(e) => setResolution(e.target.value)} rows={2} />
                </div>
                <button className="btn" type="submit" disabled={busy}>{busy ? "Resolving…" : "Resolve incident"}</button>
              </form>
            ) : (
              <div className="state">Resolved — no further action.</div>
            )}
          </div>
        )}
      </section>
    </div>
  );
}

