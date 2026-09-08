import { useCallback, useEffect, useMemo, useState } from "react";
import {
  GenesisApiError,
  approveProject,
  cancelProject,
  getAgents,
  getArtifacts,
  getDecisions,
  getDeployments,
  getFiles,
  getIssues,
  getProject,
  getProjectMetrics,
  getSecurity,
  getTests,
  getWorkflow,
  pauseProject,
  retryProject,
  rollbackProject,
  runProject,
  subscribeToStream,
} from "../api";
import type {
  AgentRun, Artifact, Decision, Deployment, GenesisEvent, Issue,
  Project, ProjectFile, ProjectMetrics, ProjectState, SecurityFinding, TestRun, Workflow,
} from "../api";
import StatusDot from "../components/StatusDot";
import WorkflowViz from "../components/WorkflowViz";
import AgentCard from "../components/AgentCard";
import ArtifactList from "../components/ArtifactList";
import LogTail, { eventToLogLine } from "../components/LogTail";
import type { LogLine } from "../components/LogTail";
import MetricGrid from "../components/MetricGrid";
import { ApproveGate } from "../components/Forms";
import WorkflowDag from "./autonomy/WorkflowDag";
import Approvals from "./autonomy/Approvals";
import Policies from "./autonomy/Policies";
import Incidents from "./autonomy/Incidents";
import Timeline from "./autonomy/Timeline";
import Costs from "./autonomy/Costs";
import Evaluations from "./autonomy/Evaluations";
import Workspace from "./autonomy/Workspace";
import Knowledge from "./autonomy/Knowledge";
import Production from "./autonomy/Production";

const TABS = [
  "overview", "workflow", "workflows", "agents", "artifacts", "files",
  "tests", "security", "deployments", "approvals", "policies",
  "timeline", "costs", "evals", "incidents", "workspace", "knowledge",
  "production", "logs", "metrics",
] as const;
export type DetailTab = (typeof TABS)[number];

function fmtUsd(n: number): string {
  return `$${n.toFixed(4)}`;
}

export default function ProjectDetail({ projectId, tab, onTab, onBack }: {
  projectId: string;
  tab: DetailTab;
  onTab: (t: DetailTab) => void;
  onBack: () => void;
}) {
  const [project, setProject] = useState<Project | null>(null);
  const [workflow, setWorkflow] = useState<Workflow | null>(null);
  const [agents, setAgents] = useState<AgentRun[]>([]);
  const [artifacts, setArtifacts] = useState<Artifact[]>([]);
  const [files, setFiles] = useState<ProjectFile[]>([]);
  const [tests, setTests] = useState<TestRun[]>([]);
  const [issues, setIssues] = useState<Issue[]>([]);
  const [findings, setFindings] = useState<SecurityFinding[]>([]);
  const [deployments, setDeployments] = useState<Deployment[]>([]);
  const [decisions, setDecisions] = useState<Decision[]>([]);
  const [metrics, setMetrics] = useState<ProjectMetrics | null>(null);
  const [lines, setLines] = useState<LogLine[]>([]);
  const [loading, setLoading] = useState(true);
  const [tabLoading, setTabLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [actionBusy, setActionBusy] = useState(false);
  const [streamOn, setStreamOn] = useState(false);

  const pushEvent = useCallback((ev: GenesisEvent) => {
    setLines((prev) => [...prev.slice(-299), eventToLogLine(ev)]);
    if (ev.type.startsWith("workflow.") || ev.type.startsWith("project.") || ev.type.startsWith("phase.")) {
      setWorkflow((prev) => {
        if (!prev) return prev;
        const payload = ev.payload ?? {};
        const phaseName = typeof payload.phase === "string" ? payload.phase : null;
        if (!phaseName) return prev;
        const nextState = ev.type.includes("failed") ? "failed" : ev.type.includes("completed") || ev.type.includes("done") ? "done" : "active";
        return {
          ...prev,
          phases: prev.phases.map((p) =>
            p.name === phaseName ? { ...p, state: nextState as typeof p.state, note: ev.type } : p,
          ),
        };
      });
    }
  }, []);

  /* base load */
  const loadBase = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [p, w] = await Promise.all([getProject(projectId), getWorkflow(projectId).catch(() => null)]);
      setProject(p);
      setWorkflow(w);
    } catch (e) {
      setError(e instanceof GenesisApiError ? e.message : "Failed to load project.");
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void loadBase();
  }, [loadBase]);

  /* SSE live events */
  useEffect(() => {
    const off = subscribeToStream(projectId, {
      onEvent: pushEvent,
      onError: () => setStreamOn(false),
    });
    setStreamOn(true);
    return () => {
      off();
      setStreamOn(false);
    };
  }, [projectId, pushEvent]);

  /* per-tab load */
  const loadTab = useCallback(async (t: DetailTab) => {
    setTabLoading(true);
    try {
      if (t === "agents") setAgents((await getAgents(projectId)).data);
      else if (t === "artifacts") setArtifacts((await getArtifacts(projectId)).data);
      else if (t === "files") setFiles((await getFiles(projectId)).data);
      else if (t === "tests") {
        const [tr, iss] = await Promise.all([getTests(projectId), getIssues(projectId).catch(() => ({ data: [] as Issue[], pagination: { page: 1, per_page: 0, total: 0 } }))]);
        setTests(tr.data);
        setIssues(iss.data);
      } else if (t === "security") setFindings((await getSecurity(projectId)).data);
      else if (t === "deployments") setDeployments((await getDeployments(projectId)).data);
      else if (t === "metrics" || t === "overview") {
        const [m, d] = await Promise.all([
          getProjectMetrics(projectId).catch(() => null),
          getDecisions(projectId).catch(() => ({ data: [] as Decision[], pagination: { page: 1, per_page: 0, total: 0 } })),
        ]);
        if (m) setMetrics(m);
        setDecisions(d.data);
      } else if (t === "workflow") {
        const w = await getWorkflow(projectId).catch(() => null);
        if (w) setWorkflow(w);
      }
    } catch {
      /* tab errors render inline as empty states; base error surface stays clean */
    } finally {
      setTabLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void loadTab(tab);
  }, [tab, loadTab]);

  async function act(fn: (id: string) => Promise<Project>) {
    setActionBusy(true);
    try {
      const p = await fn(projectId);
      setProject(p);
    } catch (e) {
      setError(e instanceof GenesisApiError ? e.message : "Action failed.");
    } finally {
      setActionBusy(false);
    }
  }

  const metricCards = useMemo(() => {
    if (!metrics) return [];
    return [
      { key: "tokens in/out", value: `${metrics.tokens_in.toLocaleString()} / ${metrics.tokens_out.toLocaleString()}`, sub: `cost ${fmtUsd(metrics.cost_usd)}` },
      { key: "builds", value: String(metrics.build_count) },
      { key: "test pass rate", value: metrics.test_pass_rate != null ? `${(metrics.test_pass_rate * 100).toFixed(1)}%` : "—", sub: metrics.coverage_pct != null ? `cov ${metrics.coverage_pct.toFixed(1)}%` : undefined },
      { key: "open issues", value: String(metrics.open_issues) },
      { key: "critical findings", value: String(metrics.critical_findings) },
    ];
  }, [metrics]);

  if (loading) {
    return (
      <div className="panel" role="status"><span className="spinner" aria-hidden="true" /> Loading project…</div>
    );
  }
  if (error && !project) {
    return (
      <div className="panel">
        <div className="alert" role="alert">{error}</div>
        <div className="btnrow">
          <button className="btn ghost" onClick={onBack}>← Projects</button>
          <button className="btn ghost" onClick={() => void loadBase()}>Retry</button>
        </div>
      </div>
    );
  }
  if (!project) return null;

  const needsApproval: boolean = (project.state as ProjectState) === "VALIDATION";

  return (
    <div className="grid">
      <section className="panel" aria-label="Project header">
        <div className="btnrow" style={{ marginBottom: 12 }}>
          <button className="btn ghost" onClick={onBack} aria-label="Back to projects">← Projects</button>
          <span className="badge teal mono">{project.id.slice(0, 8)}</span>
          <span className="badge mono" style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
            <span className={`dot ${streamOn ? "run" : "idle"}`} aria-hidden="true" />
            SSE {streamOn ? "live" : "offline"}
          </span>
        </div>
        <div style={{ display: "flex", gap: 12, alignItems: "baseline", flexWrap: "wrap" }}>
          <h1 style={{ margin: 0, fontSize: 20 }}>{project.name}</h1>
          <StatusDot state={project.state} />
        </div>
        {project.description ? (
          <p style={{ color: "var(--text-dim)", margin: "8px 0 0 0", maxWidth: 760 }}>{project.description}</p>
        ) : null}
        <div className="mono" style={{ fontSize: 12, color: "var(--text-faint)", marginTop: 8 }}>
          {project.repo_url ?? "no repo linked"} · branch {project.branch ?? "main"} · run {project.last_run_id?.slice(0, 8) ?? "—"}
        </div>
        <div className="btnrow" style={{ marginTop: 12 }} role="toolbar" aria-label="Run controls">
          <button className="btn" disabled={actionBusy} onClick={() => void act(runProject)}>Run</button>
          <button className="btn ghost" disabled={actionBusy} onClick={() => void act(pauseProject)}>Pause</button>
          <button className="btn ghost" disabled={actionBusy} onClick={() => void act(retryProject)}>Retry</button>
          <button className="btn ghost" disabled={actionBusy} onClick={() => void act(approveProject)}>Approve</button>
          <button className="btn danger" disabled={actionBusy} onClick={() => void act(cancelProject)}>Cancel</button>
          <button
            className="btn ghost"
            disabled={actionBusy}
            onClick={() => void act((id) => rollbackProject(id, deployments[0]?.id))}
          >
            Rollback
          </button>
        </div>
        {error ? <div className="alert" role="alert" style={{ marginTop: 12 }}>{error}</div> : null}
        {needsApproval ? (
          <div style={{ marginTop: 12 }}>
            <ApproveGate busy={actionBusy} onApprove={() => void act(approveProject)} />
          </div>
        ) : null}
      </section>

      <div className="tabs" role="tablist" aria-label="Project sections">
        {TABS.map((t) => (
          <button
            key={t}
            role="tab"
            aria-selected={tab === t}
            onClick={() => onTab(t)}
            onKeyDown={(e) => {
              if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
                const i = TABS.indexOf(t);
                const n = e.key === "ArrowRight" ? (i + 1) % TABS.length : (i - 1 + TABS.length) % TABS.length;
                onTab(TABS[n]);
              }
            }}
          >
            {t[0].toUpperCase() + t.slice(1)}
          </button>
        ))}
      </div>

      {tabLoading ? (
        <div className="panel" role="status"><span className="spinner" aria-hidden="true" /> Loading {tab}…</div>
      ) : null}

      {tab === "overview" ? (
        <div className="grid two">
          <section className="panel" aria-label="Overview">
            <h2>Run overview</h2>
            {workflow ? <WorkflowViz phases={workflow.phases.slice(0, 6)} /> : <div className="state">No workflow yet.</div>}
            <h2 style={{ marginTop: 16 }}>Decisions</h2>
            {decisions.length === 0 ? (
              <div className="state">No recorded decisions. Architecture choices land here with rationale.</div>
            ) : (
              <ul style={{ margin: 0, paddingLeft: 18, fontSize: 13 }}>
                {decisions.slice(0, 5).map((d) => (
                  <li key={d.id}><strong>{d.title}</strong> — {d.rationale} <span className="mono" style={{ color: "var(--text-faint)" }}>({d.created_by})</span></li>
                ))}
              </ul>
            )}
          </section>
          <section className="panel" aria-label="Key metrics">
            <h2>Key metrics</h2>
            <MetricGrid metrics={metricCards} />
          </section>
        </div>
      ) : null}

      {tab === "workflow" ? (
        <section className="panel" aria-label="Workflow">
          <div className="panel-head"><h2>Factory pipeline · run {workflow?.run_id.slice(0, 8) ?? "—"}</h2></div>
          {workflow ? <WorkflowViz phases={workflow.phases} /> : <div className="state">No workflow yet — press Run.</div>}
        </section>
      ) : null}

      {tab === "workflows" ? <WorkflowDag projectId={projectId} /> : null}

      {tab === "approvals" ? <Approvals projectId={projectId} /> : null}

      {tab === "policies" ? <Policies /> : null}

      {tab === "timeline" ? <Timeline projectId={projectId} /> : null}

      {tab === "costs" ? <Costs projectId={projectId} /> : null}

      {tab === "evals" ? <Evaluations projectId={projectId} /> : null}

      {tab === "incidents" ? <Incidents projectId={projectId} /> : null}

      {tab === "workspace" ? <Workspace projectId={projectId} /> : null}

      {tab === "knowledge" ? <Knowledge projectId={projectId} /> : null}
      {tab === "production" ? <Production projectId={projectId} /> : null}

      {tab === "agents" ? (
        <section className="panel" aria-label="Agents">
          <div className="panel-head"><h2>Agent runs · {agents.length}</h2></div>
          {agents.length === 0 ? <div className="state">No agent runs yet. Expect planner → backend → frontend → tester → reviewer → security.</div> : (
            <div className="agent-grid">
              {agents.map((a) => <AgentCard key={a.id} run={a} />)}
            </div>
          )}
        </section>
      ) : null}

      {tab === "artifacts" ? (
        <section className="panel" aria-label="Artifacts">
          <div className="panel-head"><h2>Artifacts · {artifacts.length}</h2></div>
          <ArtifactList items={artifacts} />
        </section>
      ) : null}

      {tab === "files" ? (
        <section className="panel" aria-label="Files">
          <div className="panel-head"><h2>Files · {files.length}</h2></div>
          {files.length === 0 ? <div className="state">No files indexed. Generated repo tree (src/, tests/, pyproject.toml…) appears here.</div> : (
            <table className="tbl">
              <thead><tr><th scope="col">Path</th><th scope="col">Size</th><th scope="col">Modified</th></tr></thead>
              <tbody>
                {files.map((f) => (
                  <tr key={f.path}>
                    <td className="mono" style={{ fontSize: 12.5 }}>{f.path}</td>
                    <td className="mono" style={{ fontSize: 12 }}>{f.size_bytes.toLocaleString()} B</td>
                    <td className="mono" style={{ fontSize: 12 }}>{new Date(f.modified_at).toLocaleString()}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      ) : null}

      {tab === "tests" ? (
        <div className="grid two">
          <section className="panel" aria-label="Test runs">
            <div className="panel-head"><h2>Test runs · {tests.length}</h2></div>
            {tests.length === 0 ? <div className="state">No test runs yet. Suites (pytest unit/integration/contract) report here with coverage.</div> : (
              <table className="tbl">
                <thead><tr><th scope="col">Suite</th><th scope="col">P/F/S</th><th scope="col">Cov</th><th scope="col">Status</th></tr></thead>
                <tbody>
                  {tests.map((t) => (
                    <tr key={t.id}>
                      <td className="mono">{t.suite}</td>
                      <td className="mono">{t.passed}/{t.failed}/{t.skipped}</td>
                      <td className="mono">{t.coverage_pct != null ? `${t.coverage_pct.toFixed(1)}%` : "—"}</td>
                      <td><span className={t.status === "passed" ? "badge green" : t.status === "running" ? "badge teal" : "badge red"}>{t.status}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>
          <section className="panel" aria-label="Issues">
            <div className="panel-head"><h2>Issues · {issues.length}</h2></div>
            {issues.length === 0 ? <div className="state">No open issues. BugHunter findings land here for FixEngine triage.</div> : (
              <ul style={{ listStyle: "none", margin: 0, padding: 0 }}>
                {issues.map((i) => (
                  <li key={i.id} className="artifact">
                    <span className={i.severity === "critical" || i.severity === "high" ? "badge red" : i.severity === "medium" ? "badge amber" : "badge"}>{i.severity}</span>
                    <div><div>{i.title}</div><div className="mono" style={{ fontSize: 11.5, color: "var(--text-faint)" }}>{i.kind} · {i.status}{i.file ? ` · ${i.file}${i.line ? `:${i.line}` : ""}` : ""}</div></div>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      ) : null}

      {tab === "security" ? (
        <section className="panel" aria-label="Security">
          <div className="panel-head"><h2>Security findings · {findings.length}</h2></div>
          {findings.length === 0 ? <div className="state">No findings. SAST + secret scan + dep audit report here; gate requires 0 critical, 0 secrets.</div> : (
            <table className="tbl">
              <thead><tr><th scope="col">Rule</th><th scope="col">Severity</th><th scope="col">Location</th><th scope="col">Status</th></tr></thead>
              <tbody>
                {findings.map((f) => (
                  <tr key={f.id}>
                    <td className="mono">{f.rule}<div style={{ color: "var(--text-dim)", fontSize: 12 }}>{f.message}</div></td>
                    <td><span className={f.severity === "critical" || f.severity === "high" ? "badge red" : f.severity === "medium" ? "badge amber" : "badge"}>{f.severity}</span></td>
                    <td className="mono" style={{ fontSize: 12 }}>{f.file}{f.line ? `:${f.line}` : ""}</td>
                    <td><span className="badge">{f.status}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      ) : null}

      {tab === "deployments" ? (
        <section className="panel" aria-label="Deployments">
          <div className="panel-head"><h2>Deployments · {deployments.length}</h2></div>
          {deployments.length === 0 ? <div className="state">No deployments yet. Local → staging → prod (approval-gated) with health checks.</div> : (
            <table className="tbl">
              <thead><tr><th scope="col">Env</th><th scope="col">Version</th><th scope="col">Status</th><th scope="col">Health</th><th scope="col">Created</th></tr></thead>
              <tbody>
                {deployments.map((d) => (
                  <tr key={d.id}>
                    <td><span className="badge">{d.env}</span></td>
                    <td className="mono">{d.version}</td>
                    <td><span className={d.status === "healthy" ? "badge green" : d.status === "failed" ? "badge red" : d.status === "running" ? "badge teal" : "badge amber"}>{d.status}</span></td>
                    <td className="mono" style={{ fontSize: 12 }}>{d.health ?? "—"}</td>
                    <td className="mono" style={{ fontSize: 12 }}>{new Date(d.created_at).toLocaleString()}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      ) : null}

      {tab === "logs" ? (
        <section className="panel" aria-label="Logs">
          <div className="panel-head">
            <h2>Live event log · {lines.length}</h2>
            <button className="btn ghost" onClick={() => setLines([])}>Clear</button>
          </div>
          <LogTail lines={lines} />
          <p style={{ fontSize: 12, color: "var(--text-faint)" }} className="mono">
            source: GET /api/v1/stream?project_id={project.id.slice(0, 8)} (SSE) — agent.started/progress/completed, artifact.created, test.failed, security.issue, deployment.*
          </p>
        </section>
      ) : null}

      {tab === "metrics" ? (
        <section className="panel" aria-label="Metrics">
          <div className="panel-head"><h2>Token / cost / quality</h2></div>
          <MetricGrid metrics={metricCards} />
        </section>
      ) : null}
    </div>
  );
}
