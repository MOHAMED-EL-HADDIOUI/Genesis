export interface Metric {
  key: string;
  value: string;
  sub?: string;
}

export default function MetricGrid({ metrics }: { metrics: Metric[] }) {
  if (metrics.length === 0) {
    return <div className="state" role="status">No metrics reported yet.</div>;
  }
  return (
    <div className="metric-grid" role="list" aria-label="Metrics">
      {metrics.map((m) => (
        <div key={m.key} className="metric" role="listitem">
          <div className="mk">{m.key}</div>
          <div className="mv">{m.value}</div>
          {m.sub ? <div style={{ fontSize: 11.5, color: "var(--text-dim)" }}>{m.sub}</div> : null}
        </div>
      ))}
    </div>
  );
}
