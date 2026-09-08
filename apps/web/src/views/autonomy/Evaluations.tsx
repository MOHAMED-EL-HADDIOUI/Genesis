import { useCallback, useEffect, useState } from "react";
import { GenesisApiError, listEvals } from "../../api";
import type { AgentEval } from "../../api";

function scoreOf(e: AgentEval): number | null {
  if (typeof e.score === "number") return e.score;
  if (typeof e.passed === "number" && typeof e.total === "number" && e.total > 0) {
    return e.passed / e.total;
  }
  if (typeof e.passed === "boolean") return e.passed ? 1 : 0;
  return null;
}

export default function Evaluations({ projectId }: { projectId: string }) {
  const [items, setItems] = useState<AgentEval[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await listEvals(projectId);
      setItems(res.items);
    } catch (e) {
      setError(e instanceof GenesisApiError ? e.message : "Failed to load evals.");
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void load();
  }, [load]);

  if (loading) {
    return <div className="panel" role="status"><span className="spinner" aria-hidden="true" /> Loading evaluations…</div>;
  }

  return (
    <section className="panel" aria-label="Agent evaluations">
      <div className="panel-head">
        <h2>Agent scores · {items.length}</h2>
        <button className="btn ghost" onClick={() => void load()}>Refresh</button>
      </div>
      {error ? (
        <div>
          <div className="alert" role="alert">{error}</div>
          <button className="btn ghost" onClick={() => void load()}>Retry</button>
        </div>
      ) : items.length === 0 ? (
        <div className="state" role="status">No eval rows yet. Agent evals land here newest-first with pass/total or score.</div>
      ) : (
        <table className="tbl">
          <thead><tr><th scope="col">Agent</th><th scope="col">Score</th><th scope="col">Pass/Total</th><th scope="col">Created</th></tr></thead>
          <tbody>
            {items.map((e) => {
              const s = scoreOf(e);
              return (
                <tr key={e.id}>
                  <td className="mono">{e.agent}</td>
                  <td>
                    <span className={s == null ? "badge" : s >= 0.8 ? "badge green" : s >= 0.5 ? "badge amber" : "badge red"}>
                      {s == null ? "—" : `${(s * 100).toFixed(1)}%`}
                    </span>
                  </td>
                  <td className="mono" style={{ fontSize: 12 }}>
                    {typeof e.passed === "number" && typeof e.total === "number" ? `${e.passed}/${e.total}` : "—"}
                  </td>
                  <td className="mono" style={{ fontSize: 12 }}>{new Date(e.created_at).toLocaleString()}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </section>
  );
}

