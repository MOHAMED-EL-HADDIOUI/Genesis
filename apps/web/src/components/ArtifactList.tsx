import type { Artifact } from "../api";

function fmtSize(b?: number | null): string {
  if (b == null) return "—";
  if (b < 1024) return `${b} B`;
  if (b < 1024 * 1024) return `${(b / 1024).toFixed(1)} KB`;
  return `${(b / 1024 / 1024).toFixed(2)} MB`;
}

export default function ArtifactList({ items }: { items: Artifact[] }) {
  if (items.length === 0) {
    return <div className="state" role="status">No artifacts yet. Artifacts appear here after IMPLEMENTATION produces versioned outputs.</div>;
  }
  return (
    <ul aria-label="Artifacts" style={{ listStyle: "none", margin: 0, padding: 0 }}>
      {items.map((a) => (
        <li key={a.id} className="artifact">
          <span className="aver" title={`version ${a.version}`}>v{a.version}</span>
          <div style={{ minWidth: 0 }}>
            <div className="apath">{a.path}</div>
            <div style={{ fontSize: 12, color: "var(--text-dim)" }}>
              {a.kind} · {fmtSize(a.size_bytes)} · by {a.created_by ?? "factory"} · {new Date(a.created_at).toLocaleString()}
            </div>
          </div>
          {a.sha256 ? (
            <code className="mono" style={{ marginLeft: "auto", color: "var(--text-faint)", fontSize: 11 }} title={a.sha256}>
              {a.sha256.slice(0, 8)}
            </code>
          ) : null}
        </li>
      ))}
    </ul>
  );
}
