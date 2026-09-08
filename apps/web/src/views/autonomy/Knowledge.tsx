import { useCallback, useEffect, useState } from "react";
import {
  GenesisApiError,
  createAdr,
  createBuild,
  downloadExportZip,
  getExportManifest,
  getSbom,
  getTrace,
  listAdrs,
  listBuilds,
  listVulns,
  putMemory,
  getMemory,
  seedAdrs,
  setVulnStatus,
} from "../../api";
import type { Adr, BuildAttestation, Vuln } from "../../api";

export default function Knowledge({ projectId }: { projectId: string }) {
  const [trace, setTrace] = useState<string | null>(null);
  const [adrs, setAdrs] = useState<Adr[]>([]);
  const [builds, setBuilds] = useState<BuildAttestation[]>([]);
  const [vulns, setVulns] = useState<Vuln[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [adrTitle, setAdrTitle] = useState("");
  const [memKey, setMemKey] = useState("");
  const [memValue, setMemValue] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [t, a, b, v] = await Promise.all([
        getTrace(projectId).catch(() => null),
        listAdrs(projectId).catch(() => ({ items: [] as Adr[] })),
        listBuilds(projectId).catch(() => ({ items: [] as BuildAttestation[] })),
        listVulns(projectId).catch(() => ({ items: [] as Vuln[] })),
      ]);
      setTrace(t ? JSON.stringify(t.graph ?? t, null, 2).slice(0, 2000) : null);
      setAdrs(a.items);
      setBuilds(b.items);
      setVulns(v.items);
    } catch (e) {
      setError(e instanceof GenesisApiError ? e.message : "Failed to load knowledge.");
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void load();
  }, [load]);

  async function act(label: string, fn: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      const res = await fn();
      setNote(`${label}: OK ${JSON.stringify(res).slice(0, 300)}`);
      await load();
    } catch (e) {
      setError(e instanceof GenesisApiError ? `${label}: ${e.message}` : `${label} failed.`);
    } finally {
      setBusy(false);
    }
  }

  if (loading) {
    return <div className="panel" role="status"><span className="spinner" aria-hidden="true" /> Loading knowledge…</div>;
  }

  return (
    <div className="grid">
      <section className="panel" aria-label="Knowledge">
        <div className="panel-head">
          <h2>Trace · ADRs · SBOM · builds · memory · vulns</h2>
          <div className="btnrow">
            <button className="btn ghost" onClick={() => void load()}>Refresh</button>
            <button className="btn ghost" disabled={busy} onClick={() => void act("sbom.build", () => getSbom(projectId))}>Build SBOM</button>
            <button className="btn ghost" disabled={busy} onClick={() => void act("export.manifest", () => getExportManifest(projectId))}>Export manifest</button>
            <button
              className="btn ghost"
              disabled={busy}
              onClick={() => {
                setBusy(true);
                downloadExportZip(projectId)
                  .then((blob) => {
                    const url = URL.createObjectURL(blob);
                    const a = document.createElement("a");
                    a.href = url;
                    a.download = `${projectId.slice(0, 8)}-export.zip`;
                    a.click();
                    URL.revokeObjectURL(url);
                    setNote("export.zip: download started");
                  })
                  .catch((e: unknown) => setError(e instanceof GenesisApiError ? `export.zip: ${e.message}` : "export.zip failed."))
                  .finally(() => setBusy(false));
              }}
            >
              Export ZIP
            </button>
          </div>
        </div>
        {error ? <div className="alert" role="alert">{error}</div> : null}
        {note ? <div className="alert info" role="status">{note}</div> : null}

        <div className="grid two">
          <div>
            <h3 className="mono" style={{ fontSize: 11, color: "var(--text-faint)" }}>TRACE GRAPH</h3>
            {trace ? (
              <pre className="mono" style={{ background: "#080b11", padding: 10, borderRadius: 6, overflow: "auto", maxHeight: 220 }}>{trace}</pre>
            ) : (
              <div className="state">No trace yet.</div>
            )}
          </div>
          <div>
            <h3 className="mono" style={{ fontSize: 11, color: "var(--text-faint)" }}>BUILDS · {builds.length}</h3>
            {builds.length === 0 ? (
              <div className="state">No build attestations.</div>
            ) : (
              <ul className="mono" style={{ fontSize: 12, margin: 0, paddingLeft: 18 }}>
                {builds.slice(0, 6).map((b) => (
                  <li key={b.id}>{b.id.slice(0, 8)} · {b.toolchain || "—"} · {b.commit_sha?.slice(0, 8) || "—"}</li>
                ))}
              </ul>
            )}
            <button className="btn ghost" disabled={busy} style={{ marginTop: 8 }} onClick={() => void act("build.create", () => createBuild(projectId, { toolchain: "control-center" }))}>
              Record build
            </button>
          </div>
        </div>

        <h3 className="mono" style={{ fontSize: 11, color: "var(--text-faint)", marginTop: 16 }}>ADRS · {adrs.length}</h3>
        <div className="btnrow" style={{ marginBottom: 8 }}>
          <input
            aria-label="ADR title"
            value={adrTitle}
            onChange={(e) => setAdrTitle(e.target.value)}
            placeholder="ADR title"
            style={{ background: "#0d1119", border: "1px solid var(--border)", color: "var(--text)", borderRadius: 4, padding: "8px 10px", font: "inherit", fontSize: 13, flex: "1 1 240px" }}
          />
          <button className="btn ghost" disabled={busy || adrTitle.trim().length < 2} onClick={() => { setAdrTitle(""); void act("adr.create", () => createAdr(projectId, { title: adrTitle.trim() })); }}>
            Add ADR
          </button>
          <button className="btn ghost" disabled={busy} onClick={() => void act("adr.seed", () => seedAdrs(projectId))}>Seed defaults</button>
        </div>
        {adrs.length === 0 ? (
          <div className="state">No ADRs. Seed the 0001/0002 defaults or record one.</div>
        ) : (
          <ul style={{ margin: 0, paddingLeft: 18, fontSize: 13 }}>
            {adrs.slice(0, 8).map((a) => (
              <li key={a.id}><strong className="mono">{a.num}</strong> — {a.title}</li>
            ))}
          </ul>
        )}

        <h3 className="mono" style={{ fontSize: 11, color: "var(--text-faint)", marginTop: 16 }}>MEMORY</h3>
        <div className="btnrow" style={{ marginBottom: 8 }}>
          <input aria-label="Memory key" value={memKey} onChange={(e) => setMemKey(e.target.value)} placeholder="key" className="mono" style={{ background: "#0d1119", border: "1px solid var(--border)", color: "var(--text)", borderRadius: 4, padding: "8px 10px", font: "inherit", fontSize: 13, flex: "1 1 140px" }} />
          <input aria-label="Memory value" value={memValue} onChange={(e) => setMemValue(e.target.value)} placeholder="value" style={{ background: "#0d1119", border: "1px solid var(--border)", color: "var(--text)", borderRadius: 4, padding: "8px 10px", font: "inherit", fontSize: 13, flex: "2 1 240px" }} />
          <button
            className="btn ghost"
            disabled={busy || !memKey.trim()}
            onClick={() => void act("memory.put", () => putMemory(projectId, { key: memKey.trim(), value: memValue, scope: "project" }))}
          >
            Store
          </button>
          <button
            className="btn ghost"
            disabled={busy || !memKey.trim()}
            onClick={() => void act("memory.get", () => getMemory(projectId, { key: memKey.trim() }))}
          >
            Fetch
          </button>
        </div>

        <h3 className="mono" style={{ fontSize: 11, color: "var(--text-faint)", marginTop: 16 }}>VULNS · {vulns.length}</h3>
        {vulns.length === 0 ? (
          <div className="state">No vulnerability findings.</div>
        ) : (
          <table className="tbl">
            <thead><tr><th scope="col">ID</th><th scope="col">Severity</th><th scope="col">Status</th><th scope="col">Act</th></tr></thead>
            <tbody>
              {vulns.slice(0, 10).map((v) => (
                <tr key={v.id}>
                  <td className="mono" style={{ fontSize: 12 }}>{v.id.slice(0, 8)}</td>
                  <td><span className={v.severity === "critical" || v.severity === "high" ? "badge red" : "badge"}>{v.severity}</span></td>
                  <td><span className="badge">{v.status}</span></td>
                  <td>
                    <div className="btnrow">
                      {["ack", "fixed"].map((s) => (
                        <button key={s} className="btn ghost" disabled={busy} onClick={() => void act(`vuln.${s}`, () => setVulnStatus(projectId, v.id, s))}>
                          {s}
                        </button>
                      ))}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}

