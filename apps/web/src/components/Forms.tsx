import { useState } from "react";
import type { FormEvent } from "react";

export function CreateProjectForm({ onSubmit, busy, error }: {
  onSubmit: (input: { name: string; description: string; repo_url: string; branch: string }) => Promise<void> | void;
  busy: boolean;
  error: string | null;
}) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [repoUrl, setRepoUrl] = useState("");
  const [branch, setBranch] = useState("main");

  async function handle(e: FormEvent) {
    e.preventDefault();
    await onSubmit({ name: name.trim(), description: description.trim(), repo_url: repoUrl.trim(), branch: branch.trim() || "main" });
  }

  return (
    <form onSubmit={handle} aria-label="Create project">
      <div className="field">
        <label htmlFor="np-name">Project name</label>
        <input id="np-name" value={name} onChange={(e) => setName(e.target.value)} required minLength={2} maxLength={80} placeholder="billing-service" autoComplete="off" />
      </div>
      <div className="field">
        <label htmlFor="np-desc">Idea / brief</label>
        <textarea id="np-desc" value={description} onChange={(e) => setDescription(e.target.value)} rows={3} placeholder="Expense approval API with policy checks, audit log, and Slack notifications." />
      </div>
      <div className="grid two">
        <div className="field">
          <label htmlFor="np-repo">Repo URL (optional)</label>
          <input id="np-repo" value={repoUrl} onChange={(e) => setRepoUrl(e.target.value)} placeholder="https://github.com/acme/billing" inputMode="url" autoComplete="off" />
        </div>
        <div className="field">
          <label htmlFor="np-branch">Branch</label>
          <input id="np-branch" value={branch} onChange={(e) => setBranch(e.target.value)} placeholder="main" autoComplete="off" />
        </div>
      </div>
      {error ? <div className="alert" role="alert">{error}</div> : null}
      <button className="btn" type="submit" disabled={busy || name.trim().length < 2}>
        {busy ? "Creating…" : "Create project"}
      </button>
    </form>
  );
}

export function ApproveGate({ onApprove, busy }: { onApprove: () => void; busy: boolean }) {
  return (
    <div className="alert info" role="note">
      <strong>Approval gate:</strong> production deploy is paused until a human approves.{" "}
      <button className="btn" style={{ marginLeft: 8 }} onClick={onApprove} disabled={busy}>
        {busy ? "Approving…" : "Approve deploy"}
      </button>
    </div>
  );
}
