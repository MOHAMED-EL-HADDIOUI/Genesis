import { useCallback, useEffect, useState } from "react";
import { GenesisApiError, createPolicy, deletePolicy, listPolicies, updatePolicy } from "../../api";
import type { Policy } from "../../api";

export default function Policies() {
  const [items, setItems] = useState<Policy[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [rulesJson, setRulesJson] = useState("{}");
  const [showForm, setShowForm] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await listPolicies();
      setItems(res.items);
    } catch (e) {
      setError(e instanceof GenesisApiError ? e.message : "Failed to load policies.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function toggle(p: Policy) {
    setBusy(true);
    setError(null);
    try {
      const out = await updatePolicy(p.name, { enabled: !p.enabled });
      setItems((prev) => prev.map((x) => (x.name === p.name ? out : x)));
    } catch (e) {
      setError(e instanceof GenesisApiError ? e.message : "Toggle failed.");
    } finally {
      setBusy(false);
    }
  }

  async function remove(p: Policy) {
    if (!window.confirm(`Delete policy "${p.name}"?`)) return;
    setBusy(true);
    setError(null);
    try {
      await deletePolicy(p.name);
      setItems((prev) => prev.filter((x) => x.name !== p.name));
    } catch (e) {
      setError(e instanceof GenesisApiError ? e.message : "Delete failed.");
    } finally {
      setBusy(false);
    }
  }

  async function create(e: React.FormEvent) {
    e.preventDefault();
    let rules: Record<string, unknown> = {};
    try {
      const parsed = JSON.parse(rulesJson) as unknown;
      if (typeof parsed !== "object" || parsed === null) throw new Error("not an object");
      rules = parsed as Record<string, unknown>;
    } catch {
      setFormError("Rules must be a JSON object.");
      return;
    }
    if (!name.trim()) {
      setFormError("Name is required.");
      return;
    }
    setBusy(true);
    setFormError(null);
    try {
      const p = await createPolicy({ name: name.trim(), rules, enabled: true });
      setItems((prev) => [p, ...prev]);
      setName("");
      setRulesJson("{}");
      setShowForm(false);
    } catch (err) {
      setFormError(err instanceof GenesisApiError ? err.message : "Create failed.");
    } finally {
      setBusy(false);
    }
  }

  if (loading) {
    return <div className="panel" role="status"><span className="spinner" aria-hidden="true" /> Loading policies…</div>;
  }

  return (
    <section className="panel" aria-label="Org policies">
      <div className="panel-head">
        <h2>Org policies · {items.length}</h2>
        <div className="btnrow">
          <button className="btn ghost" onClick={() => setShowForm((v) => !v)} aria-expanded={showForm}>
            {showForm ? "Close" : "New policy"}
          </button>
          <button className="btn ghost" onClick={() => void load()}>Refresh</button>
        </div>
      </div>
      {error ? <div className="alert" role="alert">{error}</div> : null}
      {showForm ? (
        <form onSubmit={create} aria-label="Create policy" style={{ border: "1px solid var(--border)", borderRadius: 6, padding: 16, marginBottom: 16, background: "var(--bg-raised)" }}>
          <div className="field">
            <label htmlFor="pol-name">Name</label>
            <input id="pol-name" value={name} onChange={(e) => setName(e.target.value)} required autoComplete="off" placeholder="genesis-defaults" />
          </div>
          <div className="field">
            <label htmlFor="pol-rules">Rules (JSON object)</label>
            <textarea id="pol-rules" value={rulesJson} onChange={(e) => setRulesJson(e.target.value)} rows={4} className="mono" spellCheck={false} />
          </div>
          {formError ? <div className="alert" role="alert">{formError}</div> : null}
          <button className="btn" type="submit" disabled={busy}>{busy ? "Creating…" : "Create policy"}</button>
        </form>
      ) : null}
      {items.length === 0 ? (
        <div className="state" role="status">No policies. The backend seeds genesis-defaults on first list.</div>
      ) : (
        <table className="tbl">
          <thead><tr><th scope="col">Name</th><th scope="col">Enabled</th><th scope="col">Rules</th><th scope="col">Act</th></tr></thead>
          <tbody>
            {items.map((p) => (
              <tr key={p.id || p.name}>
                <td className="mono">{p.name}</td>
                <td>
                  <button
                    className={`badge ${p.enabled ? "green" : ""}`}
                    style={{ cursor: "pointer", background: "transparent" }}
                    disabled={busy}
                    onClick={() => void toggle(p)}
                    aria-pressed={p.enabled}
                    aria-label={`Toggle ${p.name}`}
                  >
                    {p.enabled ? "enabled" : "disabled"}
                  </button>
                </td>
                <td className="mono" style={{ fontSize: 11.5, color: "var(--text-dim)", maxWidth: 420, overflow: "hidden", textOverflow: "ellipsis" }}>
                  {JSON.stringify(p.rules ?? p.rules_json ?? {}).slice(0, 160)}
                </td>
                <td>
                  <button className="btn danger" disabled={busy} onClick={() => void remove(p)}>Delete</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

