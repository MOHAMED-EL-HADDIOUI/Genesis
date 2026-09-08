import type { AgentRun } from "../api";

function badge(state: AgentRun["state"]): string {
  if (state === "completed") return "badge green";
  if (state === "failed") return "badge red";
  if (state === "running") return "badge teal";
  if (state === "retried" || state === "queued") return "badge amber";
  return "badge";
}

export default function AgentCard({ run }: { run: AgentRun }) {
  return (
    <article className="agent-card" aria-label={`agent ${run.agent}`}>
      <div className="aname">
        <span aria-hidden="true">{run.state === "completed" ? "✓" : run.state === "failed" ? "✕" : run.state === "running" ? "●" : "○"}</span>
        {run.agent}
      </div>
      <div className="arole">{run.role ?? "factory agent"} · attempt {run.attempt}</div>
      <div style={{ marginBottom: 8 }}>
        <span className={badge(run.state)}>{run.state}</span>
      </div>
      <dl>
        <dt>in/out</dt>
        <dd>{run.tokens_in ?? 0}/{run.tokens_out ?? 0}</dd>
        <dt>cost</dt>
        <dd>${(run.cost_usd ?? 0).toFixed(4)}</dd>
        <dt>took</dt>
        <dd>{run.duration_ms != null ? `${(run.duration_ms / 1000).toFixed(1)}s` : "—"}</dd>
      </dl>
      {run.error ? (
        <div className="mono" style={{ color: "var(--danger)", fontSize: 11.5, marginTop: 8 }} role="alert">
          {run.error}
        </div>
      ) : null}
    </article>
  );
}
