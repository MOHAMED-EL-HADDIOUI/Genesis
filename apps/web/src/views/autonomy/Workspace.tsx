import { useCallback, useEffect, useState } from "react";
import {
  GenesisApiError,
  createWorkspace,
  findCallers,
  findSymbol,
  getImpact,
  listWorkspace,
  repairWorkspace,
  runWorkspaceCmd,
  whatBreaks,
} from "../../api";

export default function Workspace({ projectId }: { projectId: string }) {
  const [files, setFiles] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [out, setOut] = useState<string | null>(null);
  const [cmd, setCmd] = useState("pytest -q");
  const [symbol, setSymbol] = useState("");
  const [impactPath, setImpactPath] = useState("app.py");

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await listWorkspace(projectId).catch(() => null);
      setFiles(res ? res.files.map((f) => f.path) : []);
    } catch (e) {
      setError(e instanceof GenesisApiError ? e.message : "Failed to load workspace.");
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void load();
  }, [load]);

  async function run(label: string, fn: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    setOut(null);
    try {
      const res = await fn();
      setOut(`${label}:\n${JSON.stringify(res, null, 2).slice(0, 4000)}`);
      if (label === "workspace.list" || label === "workspace.create") {
        const listed = await listWorkspace(projectId).catch(() => null);
        if (listed) setFiles(listed.files.map((f) => f.path));
      }
    } catch (e) {
      setError(e instanceof GenesisApiError ? `${label}: ${e.message}` : `${label} failed.`);
    } finally {
      setBusy(false);
    }
  }

  if (loading) {
    return <div className="panel" role="status"><span className="spinner" aria-hidden="true" /> Loading workspace…</div>;
  }

  return (
    <div className="grid two">
      <section className="panel" aria-label="Workspace files">
        <div className="panel-head">
          <h2>Workspace · {files.length} files</h2>
          <button className="btn ghost" onClick={() => void run("workspace.create", () => createWorkspace(projectId, "greenfield"))} disabled={busy}>
            Create / re-seed
          </button>
        </div>
        {error ? <div className="alert" role="alert">{error}</div> : null}
        {files.length === 0 ? (
          <div className="state" role="status">No workspace yet. Create one, then run commands inside the sandbox.</div>
        ) : (
          <ul className="mono" style={{ fontSize: 12, margin: 0, paddingLeft: 18, maxHeight: 280, overflow: "auto" }}>
            {files.slice(0, 100).map((f) => <li key={f}>{f}</li>)}
          </ul>
        )}
        <div className="field" style={{ marginTop: 12 }}>
          <label htmlFor="ws-cmd">Command (space-separated)</label>
          <input id="ws-cmd" value={cmd} onChange={(e) => setCmd(e.target.value)} className="mono" autoComplete="off" spellCheck={false} />
        </div>
        <div className="btnrow">
          <button className="btn" disabled={busy || !cmd.trim()} onClick={() => void run("workspace.run", () => runWorkspaceCmd(projectId, cmd.trim().split(/\s+/)))}>Run</button>
          <button className="btn ghost" disabled={busy || !cmd.trim()} onClick={() => void run("workspace.repair", () => repairWorkspace(projectId, cmd.trim().split(/\s+/)))}>Repair</button>
        </div>
      </section>

      <section className="panel" aria-label="Workspace intel">
        <h2>Impact + intel2</h2>
        <div className="field">
          <label htmlFor="ws-impact">Path for impact / what-breaks</label>
          <input id="ws-impact" value={impactPath} onChange={(e) => setImpactPath(e.target.value)} className="mono" autoComplete="off" spellCheck={false} />
        </div>
        <div className="btnrow" style={{ marginBottom: 12 }}>
          <button className="btn ghost" disabled={busy} onClick={() => void run("impact", () => getImpact(projectId, impactPath))}>Impact</button>
          <button className="btn ghost" disabled={busy || !impactPath.trim()} onClick={() => void run("intel2.breaks", () => whatBreaks(projectId, impactPath))}>What breaks</button>
        </div>
        <div className="field">
          <label htmlFor="ws-symbol">Symbol for locate / callers</label>
          <input id="ws-symbol" value={symbol} onChange={(e) => setSymbol(e.target.value)} className="mono" autoComplete="off" spellCheck={false} placeholder="function or class name" />
        </div>
        <div className="btnrow">
          <button className="btn ghost" disabled={busy || !symbol.trim()} onClick={() => void run("intel2.symbols", () => findSymbol(projectId, symbol.trim()))}>Locate symbol</button>
          <button className="btn ghost" disabled={busy || !symbol.trim()} onClick={() => void run("intel2.callers", () => findCallers(projectId, symbol.trim()))}>Callers</button>
        </div>
        {out ? (
          <pre className="mono" style={{ background: "#080b11", padding: 10, borderRadius: 6, overflow: "auto", maxHeight: 300, marginTop: 12 }}>{out}</pre>
        ) : (
          <div className="state">Run output and intel results appear here.</div>
        )}
      </section>
    </div>
  );
}

