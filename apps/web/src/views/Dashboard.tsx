import { useCallback, useEffect, useState } from "react";
import { GenesisApiError, getGlobalMetrics, listProjects } from "../api";
import type { DashboardSummary, Project } from "../api";
import StatusDot from "../components/StatusDot";

export default function Dashboard({ onOpenProject, onGoProjects }: {
  onOpenProject: (id: string) => void;
  onGoProjects: () => void;
}) {
  const [summary, setSummary] = useState<DashboardSummary | null>(null);
  const [recent, setRecent] = useState<Project[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [m, p] = await Promise.all([getGlobalMetrics(), listProjects(1, 8)]);
      setSummary(m);
      setRecent(p.data);
    } catch (e) {
      setError(e instanceof GenesisApiError ? e.message : "Failed to load dashboard.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  if (loading) {
    return (
      <div className="panel" role="status" aria-label="Loading dashboard">
        <span className="spinner" aria-hidden="true" /> Loading factory status…
      </div>
    );
  }

  if (error) {
    return (
      <div className="panel">
        <div className="alert" role="alert">{error}</div>
        <div className="btnrow">
          <button className="btn ghost" onClick={() => void load()}>Retry</button>
        </div>
        <p style={{ color: "var(--text-dim)", fontSize: 13 }}>
          Backend expected at <code className="mono">{import.meta.env.VITE_API_URL ?? "http://localhost:8000"}</code> — start it with
          <code className="mono"> uvicorn genesis_api.main:app --port 8000</code> from <code className="mono">apps/api</code>.
        </p>
      </div>
    );
  }

  const kpis = [
    { k: "Projects", v: String(summary?.projects_total ?? 0), s: `${summary?.projects_active ?? 0} active` },
    { k: "Runs (24h)", v: String(summary?.runs_24h ?? 0), s: `${summary?.failed_24h ?? 0} failed` },
    { k: "Tokens (24h)", v: (summary?.tokens_24h ?? 0).toLocaleString(), s: `$${(summary?.cost_24h_usd ?? 0).toFixed(2)} spend` },
    { k: "Critical open", v: String(summary?.open_critical ?? 0), s: "needs triage" },
  ];

  return (
    <div className="grid">
      <div className="grid kpi" role="list" aria-label="Factory KPIs">
        {kpis.map((k) => (
          <div key={k.k} className="kpi-card" role="listitem">
            <div className="k">{k.k}</div>
            <div className="v">{k.v}</div>
            <div className="s">{k.s}</div>
          </div>
        ))}
      </div>

      <div className="grid main-side">
        <section className="panel" aria-label="Recent projects">
          <div className="panel-head">
            <h2>Recent projects</h2>
            <button className="btn ghost" onClick={onGoProjects}>All projects</button>
          </div>
          {recent.length === 0 ? (
            <div className="state" role="status">No projects yet. Create one under Projects to start the IDEA → deploy loop.</div>
          ) : (
            <table className="tbl">
              <thead>
                <tr><th scope="col">Project</th><th scope="col">State</th><th scope="col">Updated</th></tr>
              </thead>
              <tbody>
                {recent.map((p) => (
                  <tr key={p.id}>
                    <td>
                      <button className="linklike" onClick={() => onOpenProject(p.id)}>{p.name}</button>
                      <div style={{ fontSize: 12, color: "var(--text-faint)" }} className="mono">{p.id.slice(0, 8)}</div>
                    </td>
                    <td><StatusDot state={p.state} /></td>
                    <td className="mono" style={{ fontSize: 12 }}>{new Date(p.updated_at).toLocaleString()}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>

        <section className="panel" aria-label="Factory pipeline">
          <h2>Pipeline</h2>
          <ol className="mono" style={{ fontSize: 12.5, margin: 0, paddingLeft: 18, color: "var(--text-dim)", lineHeight: 2 }}>
            <li>DISCOVERY → REQUIREMENTS → ARCHITECTURE</li>
            <li>DATABASE → API → IMPLEMENTATION</li>
            <li>TESTING → REVIEW → SECURITY</li>
            <li>VALIDATION → DEPLOYMENT → MONITORING</li>
          </ol>
          <p style={{ fontSize: 12.5, color: "var(--text-dim)" }}>
            Quality gates: build green, tests pass, coverage ≥ 70%, 0 critical vulns, 0 leaked secrets, deploy health-checked.
          </p>
          <div className="btnrow">
            <button className="btn" onClick={onGoProjects}>New factory run</button>
          </div>
        </section>
      </div>
    </div>
  );
}
