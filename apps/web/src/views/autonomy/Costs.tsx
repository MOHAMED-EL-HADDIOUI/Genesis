import { useCallback, useEffect, useState } from "react";
import { GenesisApiError, getBudget, getRedactionCheck } from "../../api";
import type { BudgetState } from "../../api";

function bar(pct: number, state: string): string {
  const p = Math.max(0, Math.min(100, pct));
  const fill = Math.round(p / 5);
  return `${"█".repeat(fill)}${"░".repeat(20 - fill)} ${p.toFixed(1)}% · ${state}`;
}

export default function Costs({ projectId }: { projectId: string }) {
  const [budget, setBudget] = useState<BudgetState | null>(null);
  const [patterns, setPatterns] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [b, r] = await Promise.all([
        getBudget(projectId),
        getRedactionCheck().catch(() => null),
      ]);
      setBudget(b);
      setPatterns(r ? r.pattern_count : null);
    } catch (e) {
      setError(e instanceof GenesisApiError ? e.message : "Failed to load budget.");
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void load();
  }, [load]);

  if (loading) {
    return <div className="panel" role="status"><span className="spinner" aria-hidden="true" /> Loading budget…</div>;
  }

  return (
    <section className="panel" aria-label="Budget and costs">
      <div className="panel-head">
        <h2>Budget · {projectId.slice(0, 8)}</h2>
        <button className="btn ghost" onClick={() => void load()}>Refresh</button>
      </div>
      {error ? (
        <div>
          <div className="alert" role="alert">{error}</div>
          <button className="btn ghost" onClick={() => void load()}>Retry</button>
        </div>
      ) : !budget ? (
        <div className="state" role="status">No budget data for this project.</div>
      ) : (
        <div>
          <div style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 8 }}>
            <span className={budget.state === "blocked" ? "badge red" : budget.state === "warn" ? "badge amber" : "badge green"}>
              {budget.state}
            </span>
            <span className="mono" style={{ fontSize: 13 }}>
              ${budget.spent.toFixed(4)} / ${budget.limit.toFixed(2)}
            </span>
          </div>
          <pre className="mono" role="img" aria-label={`Budget ${budget.pct.toFixed(1)} percent, state ${budget.state}`} style={{ background: "#080b11", padding: 12, borderRadius: 6, overflow: "auto", color: budget.state === "blocked" ? "var(--danger)" : budget.state === "warn" ? "var(--warn)" : "var(--ok)" }}>
            {bar(budget.pct, budget.state)}
          </pre>
          {budget.state === "warn" ? (
            <div className="alert info" role="note">Spend is near the limit — new agent runs may be throttled.</div>
          ) : null}
          {budget.state === "blocked" ? (
            <div className="alert" role="alert">Budget exhausted — runs are blocked until the limit is raised.</div>
          ) : null}
          {patterns != null ? (
            <p className="mono" style={{ fontSize: 11.5, color: "var(--text-faint)" }}>
              redaction patterns active: {patterns} (GET /api/v1/org/redaction-check)
            </p>
          ) : null}
        </div>
      )}
    </section>
  );
}

