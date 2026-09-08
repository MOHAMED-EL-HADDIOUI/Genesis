import { useCallback, useEffect, useState } from "react";
import { API_BASE, GenesisApiError, createApiKey, getHealth, getMe, login } from "./api";
import Dashboard from "./views/Dashboard";
import Projects from "./views/Projects";
import ProjectDetail from "./views/ProjectDetail";
import Policies from "./views/autonomy/Policies";
import type { DetailTab } from "./views/ProjectDetail";

type View =
  | { name: "dashboard" }
  | { name: "projects" }
  | { name: "project"; id: string; tab: DetailTab }
  | { name: "policies" }
  | { name: "settings" };

function Settings() {
  const [email, setEmail] = useState("owner@genesis.local");
  const [password, setPassword] = useState("");
  const [token, setToken] = useState(() => localStorage.getItem("genesis_token") ?? "");
  const [me, setMe] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [keyName, setKeyName] = useState("control-center");
  const [newKey, setNewKey] = useState<string | null>(null);

  async function doLogin(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setMsg(null);
    try {
      const res = await login(email, password);
      localStorage.setItem("genesis_token", res.token);
      setToken(res.token);
      setMe(`${res.user.email} · ${res.user.role} · org ${res.user.org_id.slice(0, 8)}`);
      setMsg("Signed in. Token stored in localStorage.");
    } catch (err) {
      setMsg(err instanceof GenesisApiError ? err.message : "Login failed.");
    } finally {
      setBusy(false);
    }
  }

  async function refreshMe() {
    setMsg(null);
    try {
      const u = await getMe();
      setMe(`${u.email} · ${u.role} · org ${u.org_id.slice(0, 8)}`);
    } catch (err) {
      setMe(null);
      setMsg(err instanceof GenesisApiError ? err.message : "Not authenticated.");
    }
  }

  useEffect(() => {
    if (token) void refreshMe();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className="grid two">
      <section className="panel" aria-label="Connection">
        <h2>Connection</h2>
        <div className="field">
          <label htmlFor="set-api">API base URL (VITE_API_URL)</label>
          <input id="set-api" readOnly value={API_BASE} className="mono" />
        </div>
        <p style={{ fontSize: 12.5, color: "var(--text-dim)" }}>
          Override via <code className="mono">.env</code> (<code className="mono">VITE_API_URL</code>). Dev proxy also forwards
          <code className="mono"> /api</code> → <code className="mono">http://localhost:8000</code>.
        </p>
        <div className="field">
          <label htmlFor="set-token">Bearer token</label>
          <input
            id="set-token"
            value={token}
            onChange={(e) => {
              setToken(e.target.value);
              localStorage.setItem("genesis_token", e.target.value);
            }}
            placeholder="paste JWT / HMAC token"
            className="mono"
            autoComplete="off"
            spellCheck={false}
          />
        </div>
        <div className="btnrow">
          <button className="btn ghost" onClick={refreshMe}>Who am I</button>
          <button
            className="btn ghost"
            onClick={() => {
              localStorage.removeItem("genesis_token");
              setToken("");
              setMe(null);
              setMsg("Signed out locally.");
            }}
          >
            Sign out
          </button>
        </div>
        {me ? <p className="mono" style={{ fontSize: 12.5, color: "var(--ok)" }}>{me}</p> : null}
      </section>

      <section className="panel" aria-label="Auth">
        <h2>Sign in</h2>
        <form onSubmit={doLogin}>
          <div className="field">
            <label htmlFor="set-email">Email</label>
            <input id="set-email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoComplete="username" />
          </div>
          <div className="field">
            <label htmlFor="set-pass">Password</label>
            <input id="set-pass" type="password" value={password} onChange={(e) => setPassword(e.target.value)} required autoComplete="current-password" />
          </div>
          <button className="btn" type="submit" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
        </form>
        {msg ? <div className="alert info" role="status" style={{ marginTop: 12 }}>{msg}</div> : null}

        <h2 style={{ marginTop: 20 }}>API keys</h2>
        <div className="field">
          <label htmlFor="set-keyname">Key name</label>
          <input id="set-keyname" value={keyName} onChange={(e) => setKeyName(e.target.value)} autoComplete="off" />
        </div>
        <button
          className="btn ghost"
          onClick={() => {
            setMsg(null);
            createApiKey(keyName || "control-center")
              .then((k) => {
                setNewKey(k.key);
                setMsg(`Key ${k.id.slice(0, 8)} created — copy it now, it won't be shown again.`);
              })
              .catch((err: unknown) => setMsg(err instanceof GenesisApiError ? err.message : "Key creation failed."));
          }}
        >
          Create API key
        </button>
        {newKey ? <pre className="mono" style={{ background: "#080b11", padding: 10, borderRadius: 6, overflow: "auto" }}>{newKey}</pre> : null}
      </section>
    </div>
  );
}

export default function App() {
  const [view, setView] = useState<View>({ name: "dashboard" });
  const [health, setHealth] = useState<string>("checking…");
  const [menuOpen, setMenuOpen] = useState(false);

  useEffect(() => {
    getHealth()
      .then((h) => setHealth(`${h.status} · ${h.version}`))
      .catch(() => setHealth("api unreachable"));
  }, []);

  const go = useCallback((v: View) => {
    setView(v);
    setMenuOpen(false);
    window.scrollTo(0, 0);
  }, []);

  const isActive = (n: string) =>
    (view.name === n || (view.name === "project" && n === "projects") ? "page" : undefined);

  return (
    <div className="shell">
      <header className="topbar">
        <button className="menu-btn" aria-label="Toggle navigation" aria-expanded={menuOpen} onClick={() => setMenuOpen((v) => !v)}>
          ☰
        </button>
        <div className="brand" aria-label="Genesis">
          <span className="brand-mark" aria-hidden="true">G</span>
          GENESIS <small>factory control</small>
        </div>
        <nav className={`nav ${menuOpen ? "mobile-open" : ""}`} aria-label="Primary">
          <button aria-current={isActive("dashboard")} onClick={() => go({ name: "dashboard" })}>Dashboard</button>
          <button aria-current={isActive("projects")} onClick={() => go({ name: "projects" })}>Projects</button>
          <button aria-current={isActive("policies")} onClick={() => go({ name: "policies" })}>Policies</button>
          <button aria-current={isActive("settings")} onClick={() => go({ name: "settings" })}>Settings</button>
        </nav>
        <div className="topbar-right">
          <span className="health-pill" role="status" title={API_BASE}>
            <span className={`dot ${health.startsWith("ok") ? "ok" : health.startsWith("checking") ? "run" : "bad"}`} aria-hidden="true" />
            {health} <span className="hide-sm mono">· {API_BASE}</span>
          </span>
        </div>
      </header>

      <main className="layout wide">
        {view.name === "dashboard" ? (
          <Dashboard
            onOpenProject={(id) => go({ name: "project", id, tab: "overview" })}
            onGoProjects={() => go({ name: "projects" })}
          />
        ) : null}
        {view.name === "projects" ? (
          <Projects onOpenProject={(id) => go({ name: "project", id, tab: "overview" })} />
        ) : null}
        {view.name === "project" ? (
          <ProjectDetail
            projectId={view.id}
            tab={view.tab}
            onTab={(t) => go({ name: "project", id: view.id, tab: t })}
            onBack={() => go({ name: "projects" })}
          />
        ) : null}
        {view.name === "settings" ? <Settings /> : null}
        {view.name === "policies" ? (
          <div className="grid">
            <Policies />
          </div>
        ) : null}
      </main>
    </div>
  );
}
