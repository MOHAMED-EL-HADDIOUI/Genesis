import { useCallback, useEffect, useState } from "react";
import { GenesisApiError, decideApproval, listApprovals, requestApproval } from "../../api";
import type { Approval } from "../../api";

export default function Approvals({ projectId }: { projectId: string }) {
  const [items, setItems] = useState<Approval[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [reasons, setReasons] = useState<Record<string, string>>({});
  const [title, setTitle] = useState("");
  const [kind, setKind] = useState("general");
  const [reason, setReason] = useState("");
  const [showForm, setShowForm] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await listApprovals(projectId);
      setItems(res.items);
    } catch (e) {
      setError(e instanceof GenesisApiError ? e.message : "Failed to load approvals.");
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void load();
  }, [load]);

  async function decide(a: Approval, approve: boolean) {
    setBusy(true);
    setError(null);
    try {
      const out = await decideApproval(projectId, a.id, approve, reasons[a.id] ?? "");
      setItems((prev) => prev.map((x) => (x.id === a.id ? out : x)));
    } catch (e) {
      setError(e instanceof GenesisApiError ? e.message : "Decision failed.");
    } finally {
      setBusy(false);
    }
  }

  async function create(e: React.FormEvent) {
    e.preventDefault();
    if (title.trim().length < 2) {
      setFormError("Title is required.");
      return;
    }
    setBusy(true);
    setFormError(null);
    try {
      const a = await requestApproval(projectId, { kind, title: title.trim(), reason });
      setItems((prev) => [a, ...prev]);
      setTitle("");
      setReason("");
      setShowForm(false);
    } catch (err) {
      setFormError(err instanceof GenesisApiError ? err.message : "Request failed.");
    } finally {
      setBusy(false);
    }
  }

  if (loading) {
    return <div className="panel" role="status"><span className="spinner" aria-hidden="true" /> Loading approvals…</div>;
  }

  const pending = items.filter((a) => a.decision === "pending");

  return (
    <section className="panel" aria-label="Approvals">
      <div className="panel-head">
        <h2>Approval queue · {pending.length} pending / {items.length} total</h2>
        <div className="btnrow">
          <button className="btn ghost" onClick={() => setShowForm((v) => !v)} aria-expanded={showForm}>
            {showForm ? "Close" : "Request approval"}
          </button>
          <button className="btn ghost" onClick={() => void load()}>Refresh</button>
        </div>
      </div>
      {error ? <div className="alert" role="alert">{error}</div> : null}
      {showForm ? (
        <form onSubmit={create} aria-label="Request approval" style={{ border: "1px solid var(--border)", borderRadius: 6, padding: 16, marginBottom: 16, background: "var(--bg-raised)" }}>
          <div className="grid two">
            <div className="field">
              <label htmlFor="ap-kind">Kind</label>
              <input id="ap-kind" value={kind} onChange={(e) => setKind(e.target.value)} autoComplete="off" placeholder="general / production-deployment" />
            </div>
            <div className="field">
              <label htmlFor="ap-title">Title</label>
              <input id="ap-title" value={title} onChange={(e) => setTitle(e.target.value)} required minLength={2} autoComplete="off" />
            </div>
          </div>
          <div className="field">
            <label htmlFor="ap-reason">Reason</label>
            <textarea id="ap-reason" value={reason} onChange={(e) => setReason(e.target.value)} rows={2} />
          </div>
          {formError ? <div className="alert" role="alert">{formError}</div> : null}
          <button className="btn" type="submit" disabled={busy}>{busy ? "Requesting…" : "Request"}</button>
        </form>
      ) : null}
      {items.length === 0 ? (
        <div className="state" role="status">No approval requests. Production promotion auto-opens one when required.</div>
      ) : (
        <table className="tbl">
          <thead><tr><th scope="col">Title</th><th scope="col">Kind</th><th scope="col">Decision</th><th scope="col">Reason</th><th scope="col">Act</th></tr></thead>
          <tbody>
            {items.map((a) => (
              <tr key={a.id}>
                <td>
                  {a.title}
                  <div className="mono" style={{ fontSize: 11.5, color: "var(--text-faint)" }}>
                    {a.id.slice(0, 8)} · by {a.requested_by.slice(0, 8) || "—"} · {new Date(a.created_at).toLocaleString()}
                  </div>
                </td>
                <td><span className="badge">{a.kind}</span></td>
                <td>
                  <span className={a.decision === "approved" ? "badge green" : a.decision === "rejected" ? "badge red" : "badge amber"}>
                    {a.decision}
                  </span>
                </td>
                <td>
                  {a.decision === "pending" ? (
                    <input
                      aria-label={`Decision reason for ${a.title}`}
                      value={reasons[a.id] ?? ""}
                      onChange={(e) => setReasons((p) => ({ ...p, [a.id]: e.target.value }))}
                      placeholder="reason (optional)"
                      style={{ background: "#0d1119", border: "1px solid var(--border)", color: "var(--text)", borderRadius: 4, padding: "6px 8px", font: "inherit", fontSize: 12, width: "100%" }}
                    />
                  ) : (
                    <span style={{ fontSize: 12, color: "var(--text-dim)" }}>{a.reason || "—"}</span>
                  )}
                </td>
                <td>
                  {a.decision === "pending" ? (
                    <div className="btnrow">
                      <button className="btn" disabled={busy} onClick={() => void decide(a, true)}>Approve</button>
                      <button className="btn danger" disabled={busy} onClick={() => void decide(a, false)}>Reject</button>
                    </div>
                  ) : (
                    <span className="mono" style={{ fontSize: 11.5, color: "var(--text-faint)" }}>{a.approver.slice(0, 8)}</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

