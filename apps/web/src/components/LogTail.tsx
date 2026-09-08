import { useEffect, useRef } from "react";
import type { GenesisEvent } from "../api";

export interface LogLine {
  ts: string;
  text: string;
  level: "info" | "warn" | "err";
}

export function eventToLogLine(ev: GenesisEvent): LogLine {
  const level: LogLine["level"] =
    ev.type.includes("fail") || ev.type.includes("issue") || ev.type.includes("bug") ? "err"
    : ev.type.includes("security") || ev.type.includes("retry") ? "warn"
    : "info";
  const who = ev.agent ? ` [${ev.agent}]` : "";
  return { ts: ev.ts, text: `${ev.type}${who}`, level };
}

export default function LogTail({ lines, maxHeight = 380 }: { lines: LogLine[]; maxHeight?: number }) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = ref.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [lines.length]);

  if (lines.length === 0) {
    return (
      <div className="logtail" style={{ maxHeight }} role="log" aria-label="Live event log">
        <span style={{ color: "var(--text-faint)" }}>— waiting for factory events (connect SSE via /api/v1/stream) —</span>
      </div>
    );
  }
  return (
    <div ref={ref} className="logtail" style={{ maxHeight }} role="log" aria-label="Live event log" tabIndex={0}>
      {lines.slice(-300).map((l, i) => (
        <div key={i} className={`logline ${l.level === "err" ? "err" : l.level === "warn" ? "warn" : ""}`}>
          <span className="ts">{new Date(l.ts).toLocaleTimeString()} </span>
          {l.text}
        </div>
      ))}
    </div>
  );
}
