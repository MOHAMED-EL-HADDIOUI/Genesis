import { useCallback, useEffect, useState } from "react";
import { GenesisApiError, getTimeline } from "../../api";
import type { TimelineItem } from "../../api";

export default function Timeline({ projectId }: { projectId: string }) {
  const [items, setItems] = useState<TimelineItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await getTimeline(projectId, 100);
      setItems(res.items);
    } catch (e) {
      setError(e instanceof GenesisApiError ? e.message : "Failed to load timeline.");
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void load();
  }, [load]);

  if (loading) {
    return <div className="panel" role="status"><span className="spinner" aria-hidden="true" /> Loading timeline…</div>;
  }

  return (
    <section className="panel" aria-label="Immutable timeline">
      <div className="panel-head">
        <h2>Timeline · {items.length} (immutable feed)</h2>
        <button className="btn ghost" onClick={() => void load()}>Refresh</button>
      </div>
      {error ? (
        <div>
          <div className="alert" role="alert">{error}</div>
          <button className="btn ghost" onClick={() => void load()}>Retry</button>
        </div>
      ) : items.length === 0 ? (
        <div className="state" role="status">No timeline events yet. Audit, deployment, test, incident, and approval rows appear here newest-first.</div>
      ) : (
        <ol className="flow" aria-label="Project timeline" style={{ listStyle: "none", margin: 0, padding: 0 }}>
          {items.map((it, i) => (
            <li key={`${it.ts}-${i}`} className="flow-step">
              <span className="flow-glyph" aria-hidden="true">●</span>
              <div>
                <div className="fname">{it.title ?? it.kind}</div>
                <div className="fmeta">
                  <span className="mono">{new Date(it.ts).toLocaleString()}</span>
                  <span> · {it.kind}</span>
                  {it.actor ? <span> · {it.actor.slice(0, 8)}</span> : null}
                  {it.detail ? <span> · {it.detail.slice(0, 160)}</span> : null}
                </div>
              </div>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

