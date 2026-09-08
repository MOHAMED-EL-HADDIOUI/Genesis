import { useCallback, useEffect, useState } from "react";
import {
  GenesisApiError,
  detectLayout,
  getDebt,
  getHealthIndex,
  getRuntimeStatus,
  listCloudProviders,
  listGrants,
  listSlos,
} from "../../api";
import type {
  CloudProviderInfo,
  RuntimeStatus,
  SecretGrant,
  Slo,
} from "../../api";

function badge(text: string, ok: boolean | null): JSX.Element {
  const cls = ok === true ? "badge green" : ok === false ? "badge red" : "badge amber";
  return <span className={cls}>{text}</span>;
}

/** Autonomy boundary for an action: SAFE / REQUIRES APPROVAL / BLOCKED. */
export function boundary(ok: boolean | null, needsApproval: boolean): JSX.Element {
  if (ok === false) return badge("BLOCKED", false);
  if (needsApproval) return badge("REQUIRES APPROVAL", null);
  return badge("SAFE", true);
}

export default function Production({ projectId }: { projectId: string }) {
  const [runtime, setRuntime] = useState<RuntimeStatus | null>(null);
  const [cloud, setCloud] = useState<Record<string, CloudProviderInfo> | null>(null);
  const [grants, setGrants] = useState<SecretGrant[] | null>(null);
  const [slos, setSlos] = useState<Slo[] | null>(null);
  const [debt, setDebt] = useState<Record<string, unknown> | null>(null);
  const [health, setHealth] = useState<Record<string, unknown> | null>(null);
  const [layout, setLayout] = useState<Record<string, unknown> | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [rt, cp, gr, sl, db, hi, lo] = await Promise.all([
        getRuntimeStatus().catch(() => null),
        listCloudProviders().catch(() => null),
        listGrants().catch(() => null),
        listSlos(projectId).catch(() => null),
        getDebt(projectId).catch(() => null),
        getHealthIndex(projectId).catch(() => null),
        detectLayout(projectId).catch(() => null),
      ]);
      setRuntime(rt);
      setCloud(cp ? cp.providers : null);
      setGrants(gr ? gr.items : null);
      setSlos(sl ? sl.items : null);
      setDebt(db);
      setHealth(hi);
      setLayout(lo);
    } catch (e) {
      setError(e instanceof GenesisApiError ? e.message : "Failed to load production data.");
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void load();
  }, [load]);

  if (loading) {
    return <div className="panel" role="status"><span className="spinner" aria-hidden="true" /> Loading production…</div>;
  }

  return (
    <div>
      <section className="panel" aria-label="Execution runtime">
        <div className="panel-head">
          <h2>Runtime</h2>
          <button className="btn ghost" onClick={() => void load()}>Refresh</button>
        </div>
        {error ? <div className="alert" role="alert">{error}</div> : null}
        {!runtime ? (
          <div className="state" role="status">Runtime status unavailable.</div>
        ) : (
          <div>
            <div style={{ marginBottom: 8 }}>Selected: <strong>{runtime.selected}</strong></div>
            {Object.entries(runtime.runtimes).map(([name, p]) => (
              <div key={name} style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 4 }}>
                {badge(p.ok ? "PASS" : "SKIPPED", p.ok ? true : null)}
                <code>{name}</code>
                <span className="muted">{p.version ?? p.reason ?? ""}</span>
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="panel" aria-label="Cloud providers">
        <div className="panel-head"><h2>Cloud</h2></div>
        {!cloud ? (
          <div className="state" role="status">Cloud providers unavailable.</div>
        ) : (
          Object.entries(cloud).map(([name, p]) => (
            <div key={name} style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 4 }}>
              {badge(p.ok ? "LIVE" : "SKIPPED", p.ok ? true : null)}
              <code>{name}</code>
              <span className="muted">{p.reason ?? (p.capabilities ?? []).join(", ")}</span>
            </div>
          ))
        )}
      </section>

      <section className="panel" aria-label="Secrets">
        <div className="panel-head"><h2>Secret grants</h2></div>
        {!grants || grants.length === 0 ? (
          <div className="state" role="status">No secret grants. Values are never shown.</div>
        ) : (
          grants.map((g) => (
            <div key={g.name} style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 4 }}>
              <code>{g.name}</code>
              <span className="muted">{g.provider}</span>
              {boundary(true, false)}
            </div>
          ))
        )}
      </section>

      <section className="panel" aria-label="SLOs">
        <div className="panel-head"><h2>SLOs</h2></div>
        {!slos || slos.length === 0 ? (
          <div className="state" role="status">No SLOs defined for this project.</div>
        ) : (
          slos.map((s) => (
            <div key={s.id} style={{ marginBottom: 4 }}>
              <code>{s.name}</code>
              <span className="muted"> avail {s.availability}% · p95 {s.latency_p95_ms}ms · err {s.error_rate}</span>
            </div>
          ))
        )}
      </section>

      <section className="panel" aria-label="Repository and health">
        <div className="panel-head"><h2>Repository &amp; health</h2></div>
        <div style={{ marginBottom: 4 }}>Layout: <code>{String((layout as { layout?: string } | null)?.layout ?? "unknown")}</code></div>
        <div style={{ marginBottom: 4 }}>Debt items: <code>{String((debt as { count?: number; total?: number } | null)?.count ?? (debt as { total?: number } | null)?.total ?? "—")}</code></div>
        <div>Health index: <code>{JSON.stringify(health ?? "—").slice(0, 160)}</code></div>
      </section>
    </div>
  );
}
