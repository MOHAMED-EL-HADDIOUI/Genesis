import type { PhaseInfo } from "../api";

function glyph(state: PhaseInfo["state"]): string {
  if (state === "done") return "✓";
  if (state === "active") return "●";
  if (state === "failed") return "✕";
  if (state === "skipped") return "–";
  return "○";
}

function fmtMs(ms?: number | null): string {
  if (ms == null) return "";
  if (ms < 1000) return `${ms}ms`;
  const s = ms / 1000;
  if (s < 60) return `${s.toFixed(1)}s`;
  return `${(s / 60).toFixed(1)}m`;
}

export default function WorkflowViz({ phases }: { phases: PhaseInfo[] }) {
  if (phases.length === 0) {
    return <div className="state" role="status">No workflow phases yet — run the project to start the pipeline.</div>;
  }
  return (
    <ol className="flow" aria-label="Factory pipeline phases" style={{ listStyle: "none", margin: 0, padding: 0 }}>
      {phases.map((p) => (
        <li
          key={p.name}
          className={`flow-step ${p.state === "done" ? "done" : p.state === "active" ? "active" : p.state === "failed" ? "failed" : ""}`}
        >
          <span className="flow-glyph" aria-hidden="true">{glyph(p.state)}</span>
          <div>
            <div className="fname">{p.name}</div>
            <div className="fmeta">
              {p.agent ? <span>agent:{p.agent} </span> : null}
              {p.duration_ms != null ? <span>· {fmtMs(p.duration_ms)} </span> : null}
              {p.note ? <span>· {p.note}</span> : null}
              {p.state === "active" ? <span> · running</span> : null}
            </div>
          </div>
        </li>
      ))}
    </ol>
  );
}
