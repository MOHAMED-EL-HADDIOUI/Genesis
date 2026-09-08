import type { ProjectState } from "../api";

const STATE_TONE: Record<string, "ok" | "warn" | "bad" | "idle" | "run"> = {
  COMPLETED: "ok",
  MONITORING: "ok",
  FAILED: "bad",
  CANCELLED: "idle",
  PAUSED: "warn",
  CREATED: "idle",
  DISCOVERY: "run",
  REQUIREMENTS: "run",
  ARCHITECTURE: "run",
  DATABASE: "run",
  API: "run",
  IMPLEMENTATION: "run",
  TESTING: "run",
  REVIEW: "run",
  SECURITY: "run",
  VALIDATION: "run",
  DEPLOYMENT: "run",
};

export default function StatusDot({ state, label }: { state: ProjectState | string; label?: string }) {
  const tone = STATE_TONE[state] ?? "idle";
  const text = label ?? state;
  return (
    <span className="status-line" role="status" aria-label={`status ${text}`}>
      <span className={`dot ${tone}`} aria-hidden="true" />
      <span className="mono">{text}</span>
    </span>
  );
}
