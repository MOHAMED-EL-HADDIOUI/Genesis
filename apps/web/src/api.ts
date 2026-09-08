/* Genesis API client — typed fetch wrapper for /api/v1 + SSE helper. */

export const API_BASE: string =
  (import.meta.env.VITE_API_URL as string | undefined) ?? "http://localhost:8000";

export interface ApiErrorBody {
  code: string;
  message: string;
  details?: unknown;
}

export class GenesisApiError extends Error {
  status: number;
  code: string;
  details?: unknown;
  constructor(status: number, body: ApiErrorBody) {
    super(body.message || `Request failed (${status})`);
    this.name = "GenesisApiError";
    this.status = status;
    this.code = body.code;
    this.details = body.details;
  }
}

export interface Pagination {
  page: number;
  per_page: number;
  total: number;
}

export interface Paginated<T> {
  data: T[];
  pagination: Pagination;
}

/* ---------- domain types ---------- */

export type ProjectState =
  | "CREATED" | "DISCOVERY" | "REQUIREMENTS" | "ARCHITECTURE" | "DATABASE"
  | "API" | "IMPLEMENTATION" | "TESTING" | "REVIEW" | "SECURITY"
  | "VALIDATION" | "DEPLOYMENT" | "MONITORING" | "COMPLETED"
  | "FAILED" | "PAUSED" | "CANCELLED";

export interface Project {
  id: string;
  org_id: string;
  name: string;
  key?: string | null;
  repo_url?: string | null;
  state: ProjectState | string;
  status?: string | null;
  current_phase?: string | null;
  created_at: string;
  updated_at: string;
  last_run_id?: string | null;
  branch?: string | null;
  description?: string | null;
  factory?: Record<string, unknown> | null;
}

export interface PhaseInfo {
  name: string;
  state: "done" | "active" | "pending" | "failed" | "skipped";
  agent?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
  duration_ms?: number | null;
  note?: string | null;
}

export interface Workflow {
  project_id: string;
  run_id: string;
  state: ProjectState;
  phases: PhaseInfo[];
  updated_at: string;
}

export type AgentRunState = "queued" | "running" | "completed" | "failed" | "retried" | "cancelled";

export interface AgentRun {
  id: string;
  project_id: string;
  run_id: string;
  agent: string;
  role?: string | null;
  state: AgentRunState;
  attempt: number;
  tokens_in?: number | null;
  tokens_out?: number | null;
  cost_usd?: number | null;
  duration_ms?: number | null;
  error?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
}

export interface Artifact {
  id: string;
  project_id: string;
  run_id: string;
  kind: string;
  path: string;
  version: number;
  size_bytes?: number | null;
  sha256?: string | null;
  created_at: string;
  created_by?: string | null;
}

export interface Issue {
  id: string;
  project_id: string;
  kind: string;
  severity: "critical" | "high" | "medium" | "low" | "info";
  title: string;
  file?: string | null;
  line?: number | null;
  status: "open" | "fixed" | "wontfix" | "ack";
  created_at: string;
}

export interface TestRun {
  id: string;
  project_id: string;
  run_id: string;
  suite: string;
  passed: number;
  failed: number;
  skipped: number;
  coverage_pct?: number | null;
  duration_ms?: number | null;
  status: "passed" | "failed" | "running";
  created_at: string;
}

export interface SecurityFinding {
  id: string;
  project_id: string;
  rule: string;
  severity: "critical" | "high" | "medium" | "low";
  file: string;
  line?: number | null;
  message: string;
  status: "open" | "fixed" | "ack";
}

export interface Deployment {
  id: string;
  project_id: string;
  env: string;
  environment?: string;
  strategy?: "rolling" | "blue-green" | "canary" | string;
  traffic_pct?: number | null;
  health_url?: string | null;
  status: string;
  version: string;
  url?: string | null;
  health?: string | null;
  created_at: string;
}

export interface RiskHotspot {
  path: string;
  score: number;
  factors: Record<string, unknown>;
}

export interface SearchHit {
  path: string;
  score: number;
  snippet: string;
}

export interface ProjectFile {
  path: string;
  size_bytes: number;
  modified_at: string;
}

export interface ProjectMetrics {
  project_id: string;
  tokens_in: number;
  tokens_out: number;
  cost_usd: number;
  build_count: number;
  test_pass_rate?: number | null;
  coverage_pct?: number | null;
  open_issues: number;
  critical_findings: number;
}

export interface Decision {
  id: string;
  project_id: string;
  title: string;
  rationale: string;
  created_at: string;
  created_by: string;
}

export interface GenesisEvent {
  type: string;
  project_id?: string | null;
  run_id?: string | null;
  agent?: string | null;
  payload?: Record<string, unknown> | null;
  ts: string;
}

export interface AuthUser {
  id: string;
  email: string;
  org_id: string;
  role: string;
}

export interface Health {
  status: "ok" | "degraded" | "down";
  version: string;
  uptime_s?: number | null;
}

export interface DashboardSummary {
  projects_total: number;
  projects_active: number;
  runs_24h: number;
  failed_24h: number;
  tokens_24h: number;
  cost_24h_usd: number;
  open_critical: number;
}

/* ---------- low-level fetch ---------- */

function authHeaders(): Record<string, string> {
  const token = localStorage.getItem("genesis_token");
  return token ? { Authorization: `Bearer ${token}` } : {};
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: {
        "Content-Type": "application/json",
        ...authHeaders(),
        ...(init?.headers ?? {}),
      },
    });
  } catch {
    throw new GenesisApiError(0, { code: "network_error", message: `Cannot reach API at ${API_BASE}. Is the backend running?` });
  }
  if (res.status === 204) return undefined as unknown as T;
  const text = await res.text();
  const body = text ? (JSON.parse(text) as unknown) : null;
  if (!res.ok) {
    const err = (body as { error?: ApiErrorBody } | null)?.error;
    throw new GenesisApiError(res.status, err ?? { code: `http_${res.status}`, message: res.statusText });
  }
  return body as T;
}

function qs(params?: Record<string, string | number | undefined>): string {
  if (!params) return "";
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined) sp.set(k, String(v));
  }
  const s = sp.toString();
  return s ? `?${s}` : "";
}

/* ---------- auth (backend returns access_token; normalize to token) ---------- */

type RawAuth = { token?: string; access_token?: string; user: AuthUser; org?: unknown };

async function normalizeAuth(p: Promise<RawAuth>): Promise<{ token: string; user: AuthUser }> {
  const raw = await p;
  return { token: raw.token ?? raw.access_token ?? "", user: raw.user };
}

export function login(email: string, password: string): Promise<{ token: string; user: AuthUser }> {
  return normalizeAuth(request<RawAuth>("/api/v1/auth/login", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  }));
}

export function register(email: string, password: string, org?: string): Promise<{ token: string; user: AuthUser }> {
  return normalizeAuth(request<RawAuth>("/api/v1/auth/register", {
    method: "POST",
    body: JSON.stringify({ email, password, org_name: org }),
  }));
}

export function getMe(): Promise<AuthUser> {
  return request<AuthUser>("/api/v1/auth/me");
}

export function createApiKey(name: string): Promise<{ key: string; id: string }> {
  return request<{ key: string; id: string }>("/api/v1/auth/keys", {
    method: "POST",
    body: JSON.stringify({ name }),
  });
}

export type OAuthProvider = "github" | "google";

export function oauthStart(provider: OAuthProvider): Promise<{ authorization_url: string; state: string }> {
  return request<{ authorization_url: string; state: string }>(
    `/api/v1/auth/oauth/${encodeURIComponent(provider)}/start`,
  );
}

export function oauthCallback(
  provider: OAuthProvider, code: string, state: string,
): Promise<{ token: string; user: AuthUser }> {
  return normalizeAuth(request<RawAuth>(`/api/v1/auth/oauth/${encodeURIComponent(provider)}/callback`, {
    method: "POST",
    body: JSON.stringify({ code, state }),
  }));
}

/* ---------- projects (backend envelope is {items,total,limit,offset}) ---------- */

type RawList<T> =
  | { items: T[]; total: number; limit?: number; offset?: number }
  | Paginated<T>;

async function normalizeList<T>(p: Promise<RawList<T>>): Promise<Paginated<T>> {
  const raw = await p;
  if (Array.isArray((raw as { items?: unknown }).items)) {
    const r = raw as { items: T[]; total: number; limit?: number; offset?: number };
    const per_page = r.limit ?? r.items.length;
    const page = per_page ? Math.floor((r.offset ?? 0) / per_page) + 1 : 1;
    return { data: r.items, pagination: { page, per_page, total: r.total } };
  }
  return raw as Paginated<T>;
}

export function listProjects(page = 1, per_page = 20): Promise<Paginated<Project>> {
  const limit = per_page;
  const offset = (page - 1) * per_page;
  return normalizeList<Project>(request<RawList<Project>>(`/api/v1/projects${qs({ limit, offset })}`));
}

export function getProject(id: string): Promise<Project> {
  return request<Project>(`/api/v1/projects/${encodeURIComponent(id)}`);
}

export function createProject(input: { name: string; description?: string; repo_url?: string; branch?: string }): Promise<Project> {
  return request<Project>("/api/v1/projects", { method: "POST", body: JSON.stringify(input) });
}

export function runProject(id: string): Promise<Project> {
  return request<Project>(`/api/v1/projects/${encodeURIComponent(id)}/run`, { method: "POST" });
}
export function pauseProject(id: string): Promise<Project> {
  return request<Project>(`/api/v1/projects/${encodeURIComponent(id)}/pause`, { method: "POST" });
}
export function cancelProject(id: string): Promise<Project> {
  return request<Project>(`/api/v1/projects/${encodeURIComponent(id)}/cancel`, { method: "POST" });
}
export function approveProject(id: string): Promise<Project> {
  return request<Project>(`/api/v1/projects/${encodeURIComponent(id)}/approve`, { method: "POST" });
}
export function retryProject(id: string): Promise<Project> {
  return request<Project>(`/api/v1/projects/${encodeURIComponent(id)}/retry`, { method: "POST" });
}
export function rollbackProject(id: string, deployment_id?: string): Promise<Project> {
  return request<Project>(`/api/v1/projects/${encodeURIComponent(id)}/rollback`, {
    method: "POST",
    body: JSON.stringify(deployment_id ? { deployment_id } : {}),
  });
}

/* ---------- project detail resources ---------- */

export function getWorkflow(id: string): Promise<Workflow> {
  return request<Workflow>(`/api/v1/projects/${encodeURIComponent(id)}/workflow`);
}
export function getAgents(id: string): Promise<Paginated<AgentRun>> {
  return normalizeList<AgentRun>(request<RawList<AgentRun>>(`/api/v1/projects/${encodeURIComponent(id)}/agents`));
}
export function getArtifacts(id: string): Promise<Paginated<Artifact>> {
  return normalizeList<Artifact>(request<RawList<Artifact>>(`/api/v1/projects/${encodeURIComponent(id)}/artifacts`));
}
export function getIssues(id: string): Promise<Paginated<Issue>> {
  return normalizeList<Issue>(request<RawList<Issue>>(`/api/v1/projects/${encodeURIComponent(id)}/issues`));
}
export function getTests(id: string): Promise<Paginated<TestRun>> {
  return normalizeList<TestRun>(request<RawList<TestRun>>(`/api/v1/projects/${encodeURIComponent(id)}/tests`));
}
export function getSecurity(id: string): Promise<Paginated<SecurityFinding>> {
  return normalizeList<SecurityFinding>(request<RawList<SecurityFinding>>(`/api/v1/projects/${encodeURIComponent(id)}/security`));
}
export function getDeployments(id: string): Promise<Paginated<Deployment>> {
  return normalizeList<Deployment>(request<RawList<Deployment>>(`/api/v1/projects/${encodeURIComponent(id)}/deployments`));
}

export function createStrategicDeployment(
  id: string,
  input: { environment?: string; strategy: "rolling" | "blue-green" | "canary"; version?: string; health_url?: string },
): Promise<Deployment> {
  return request<Deployment>(`/api/v1/projects/${encodeURIComponent(id)}/deployments/advanced`, {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export function advanceDeployment(projectId: string, deploymentId: string): Promise<Deployment> {
  return request<Deployment>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/deployments/${encodeURIComponent(deploymentId)}/advance`,
    { method: "POST" },
  );
}

export function rollbackDeployment(projectId: string, deploymentId: string): Promise<Deployment> {
  return request<Deployment>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/deployments/${encodeURIComponent(deploymentId)}/rollback`,
    { method: "POST" },
  );
}

export function getRiskHotspots(id: string, limit = 10): Promise<{ project_id: string; hotspots: RiskHotspot[]; issues_created: number }> {
  return request(`/api/v1/projects/${encodeURIComponent(id)}/risk${qs({ limit })}`);
}

export function searchProjectCode(id: string, q: string, limit = 5): Promise<{ project_id: string; query: string; results: SearchHit[] }> {
  return request(`/api/v1/projects/${encodeURIComponent(id)}/search${qs({ q, limit })}`);
}
export function getFiles(id: string): Promise<Paginated<ProjectFile>> {
  return normalizeList<ProjectFile>(request<RawList<ProjectFile>>(`/api/v1/projects/${encodeURIComponent(id)}/files`));
}
export function getProjectMetrics(id: string): Promise<ProjectMetrics> {
  return request<ProjectMetrics>(`/api/v1/projects/${encodeURIComponent(id)}/metrics`);
}
export function getDecisions(id: string): Promise<Paginated<Decision>> {
  return normalizeList<Decision>(request<RawList<Decision>>(`/api/v1/projects/${encodeURIComponent(id)}/decisions`));
}

/* ---------- platform ---------- */

export function getGlobalMetrics(): Promise<DashboardSummary> {
  return request<DashboardSummary>("/api/v1/metrics");
}
export function getHealth(): Promise<Health> {
  return request<Health>("/api/v1/health");
}
export function getReady(): Promise<{ ready: boolean }> {
  return request<{ ready: boolean }>("/api/v1/ready");
}

/* ---------- SSE stream ---------- */

export interface StreamHandlers {
  onEvent: (ev: GenesisEvent) => void;
  onError?: (err: Event) => void;
}

/** Subscribe to live factory events. Returns an unsubscribe function. */
export function subscribeToStream(projectId: string | null, handlers: StreamHandlers): () => void {
  const url = projectId
    ? `${API_BASE}/api/v1/stream?project_id=${encodeURIComponent(projectId)}`
    : `${API_BASE}/api/v1/stream`;
  const es = new EventSource(url);
  es.onmessage = (msg: MessageEvent<string>) => {
    try {
      const ev = JSON.parse(msg.data) as GenesisEvent;
      handlers.onEvent(ev);
    } catch {
      /* ignore malformed frames */
    }
  };
  es.onerror = (e: Event) => {
    handlers.onError?.(e);
  };
  return () => es.close();
}

/* ================= v0.3 autonomy API =================
 * Typed clients for routers/workflows.py, governance.py, workspace.py,
 * knowledge.py, safety.py and system.py. Path shapes mirror the router
 * prefixes exactly (see those files before changing a path here).
 * export/prom helpers are forward-compatible best-effort clients —
 * no export or prom-text route exists in this backend cut.
 */

export interface DagTask {
  id: string;
  agent?: string | null;
  title?: string | null;
  deps?: string[];
  status?: string | null;
  attempts?: number | null;
  error?: string | null;
}

export interface DurableWorkflow {
  id: string;
  project_id: string;
  org_id?: string;
  kind?: string;
  status?: string;
  tasks?: DagTask[];
  levels?: string[][];
  created_at?: string;
  updated_at?: string;
}

export interface Approval {
  id: string;
  project_id: string;
  kind: string;
  title: string;
  reason: string;
  risk: string;
  diff: string;
  evidence: Record<string, unknown>;
  requested_by: string;
  approver: string;
  decision: "pending" | "approved" | "rejected" | string;
  decided_at: string;
  created_at: string;
}

export interface Policy {
  id: string;
  org_id?: string;
  name: string;
  rules?: Record<string, unknown> | unknown;
  rules_json?: unknown;
  enabled: boolean;
  created_at?: string;
  updated_at?: string;
}

export interface AgentEval {
  id: string;
  project_id: string;
  agent: string;
  score?: number | null;
  passed?: number | boolean | null;
  total?: number | null;
  details?: Record<string, unknown> | null;
  created_at: string;
}

export interface BudgetState {
  project_id: string;
  spent: number;
  limit: number;
  pct: number;
  state: "ok" | "warn" | "blocked" | string;
}

export interface PromoteResult {
  id?: string;
  environment?: string;
  status?: string;
  version?: string;
  approval_required?: boolean;
  approval_id?: string;
  deployment_id?: string;
  to?: string;
}

export interface WorkspaceFile {
  path: string;
  size_bytes?: number;
  kind?: string;
}

export interface WorkspaceRunResult {
  project_id: string;
  ok?: boolean;
  exit_code?: number | null;
  stdout?: string;
  stderr?: string;
  timed_out?: boolean;
  duration_ms?: number | null;
}

export interface RepairResult {
  project_id: string;
  fixed: boolean;
  attempts: number;
  status: string;
  elapsed_s?: number;
}

export interface TimelineItem {
  kind: string;
  ts: string;
  title?: string;
  detail?: string;
  actor?: string;
  ref_id?: string;
}

export interface TraceGraph {
  nodes?: Array<Record<string, unknown>>;
  edges?: Array<Record<string, unknown>>;
}

export interface Adr {
  id: string;
  num: string;
  title: string;
  context?: string;
  decision?: string;
  alternatives?: string;
  reasoning?: string;
  consequences?: string;
  agent?: string;
  evidence?: string;
  created_at?: string;
}

export interface SbomDoc {
  project_id: string;
  sbom_id: string;
  format: string;
  components: Array<Record<string, unknown>>;
}

export interface BuildAttestation {
  id: string;
  project_id: string;
  commit_sha?: string;
  toolchain?: string;
  artifact_hash?: string;
  created_at?: string;
}

export interface MemoryEntry {
  id: string;
  key: string;
  value: string;
  scope: string;
  agent?: string;
  created_at?: string;
  updated_at?: string;
}

export interface Vuln {
  id: string;
  severity: string;
  status: string;
  title?: string;
  file?: string | null;
  line?: number | null;
  confidence?: number | null;
  cve?: string | null;
  remediation?: string | null;
}

export interface Incident {
  id: string;
  project_id: string;
  title: string;
  severity: string;
  status: string;
  diagnosis?: string;
  resolution?: string;
  evidence?: string;
  event_count?: number;
  created_at?: string;
  resolved_at?: string | null;
}

export interface RedactionCheck {
  org_id: string;
  pattern_count: number;
  patterns: string[];
}

export interface SystemMetrics {
  version: string;
  uptime_seconds: number;
  tables: Record<string, number>;
  model_spend_usd: number;
}

/* ---------- durable workflows (routers/workflows.py) ---------- */

export function createWorkflow(
  projectId: string,
  input: { kind?: string; tasks: DagTask[] },
): Promise<DurableWorkflow> {
  return request<DurableWorkflow>(`/api/v1/projects/${encodeURIComponent(projectId)}/workflows`, {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export function listWorkflows(projectId: string, limit = 50, offset = 0): Promise<{ items: DurableWorkflow[]; total: number; limit: number; offset: number }> {
  return request(`/api/v1/projects/${encodeURIComponent(projectId)}/workflows${qs({ limit, offset })}`);
}

export function getDurableWorkflow(projectId: string, workflowId: string): Promise<DurableWorkflow> {
  return request<DurableWorkflow>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/workflows/${encodeURIComponent(workflowId)}`,
  );
}

export function startWorkflow(projectId: string, workflowId: string): Promise<DurableWorkflow> {
  return request<DurableWorkflow>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/workflows/${encodeURIComponent(workflowId)}/start`,
    { method: "POST" },
  );
}

export function retryWorkflow(projectId: string, workflowId: string, task_id?: string): Promise<DurableWorkflow> {
  return request<DurableWorkflow>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/workflows/${encodeURIComponent(workflowId)}/retry`,
    { method: "POST", body: JSON.stringify(task_id ? { task_id } : {}) },
  );
}

export function cancelWorkflow(projectId: string, workflowId: string): Promise<DurableWorkflow> {
  return request<DurableWorkflow>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/workflows/${encodeURIComponent(workflowId)}/cancel`,
    { method: "POST" },
  );
}

/* ---------- approvals / policies / evals / budget / promote (routers/governance.py) ---------- */

export function listApprovals(projectId: string): Promise<{ items: Approval[] }> {
  return request(`/api/v1/projects/${encodeURIComponent(projectId)}/approvals`);
}

export function requestApproval(
  projectId: string,
  input: { kind?: string; title: string; reason?: string; risk?: string; diff?: string; evidence?: Record<string, unknown> },
): Promise<Approval> {
  return request<Approval>(`/api/v1/projects/${encodeURIComponent(projectId)}/approvals`, {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export function decideApproval(projectId: string, approvalId: string, approve: boolean, reason?: string): Promise<Approval> {
  return request<Approval>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/approvals/${encodeURIComponent(approvalId)}/decide`,
    { method: "POST", body: JSON.stringify({ approve, reason: reason ?? "" }) },
  );
}

export function listPolicies(org_id?: string): Promise<{ org_id: string; items: Policy[]; total: number }> {
  return request(`/api/v1/org/policies${qs({ org_id })}`);
}

export function createPolicy(input: { name: string; rules?: Record<string, unknown>; enabled?: boolean }): Promise<Policy> {
  return request<Policy>("/api/v1/org/policies", { method: "POST", body: JSON.stringify(input) });
}

export function updatePolicy(name: string, input: { rules?: Record<string, unknown> | null; enabled?: boolean | null }): Promise<Policy> {
  return request<Policy>(`/api/v1/org/policies/${encodeURIComponent(name)}`, {
    method: "PUT",
    body: JSON.stringify(input),
  });
}

export function deletePolicy(name: string): Promise<void> {
  return request<void>(`/api/v1/org/policies/${encodeURIComponent(name)}`, { method: "DELETE" });
}

export function listEvals(projectId: string, limit = 50, offset = 0): Promise<{ items: AgentEval[] }> {
  return request(`/api/v1/projects/${encodeURIComponent(projectId)}/evals${qs({ limit, offset })}`);
}

export function getBudget(projectId: string): Promise<BudgetState> {
  return request<BudgetState>(`/api/v1/projects/${encodeURIComponent(projectId)}/budget`);
}

export function promoteDeployment(projectId: string, deployment_id: string, to = "production"): Promise<PromoteResult> {
  return request<PromoteResult>(`/api/v1/projects/${encodeURIComponent(projectId)}/promote`, {
    method: "POST",
    body: JSON.stringify({ deployment_id, to }),
  });
}

/* ---------- workspace (routers/workspace.py) ---------- */

export function createWorkspace(projectId: string, source = "greenfield"): Promise<{ project_id: string; source: string; files: number; dirs: number }> {
  return request(`/api/v1/projects/${encodeURIComponent(projectId)}/workspace`, {
    method: "POST",
    body: JSON.stringify({ source }),
  });
}

export function listWorkspace(projectId: string, path = ""): Promise<{ project_id: string; files: WorkspaceFile[] }> {
  return request(`/api/v1/projects/${encodeURIComponent(projectId)}/workspace${qs({ path })}`);
}

export function runWorkspaceCmd(projectId: string, cmd: string[] | string, timeout = 60): Promise<WorkspaceRunResult> {
  return request<WorkspaceRunResult>(`/api/v1/projects/${encodeURIComponent(projectId)}/workspace/run`, {
    method: "POST",
    body: JSON.stringify({ cmd, timeout }),
  });
}

export function repairWorkspace(projectId: string, failing_cmd: string[] | string, phase = "test"): Promise<RepairResult> {
  return request<RepairResult>(`/api/v1/projects/${encodeURIComponent(projectId)}/repair`, {
    method: "POST",
    body: JSON.stringify({ failing_cmd, phase }),
  });
}

export function getImpact(projectId: string, path = "app.py"): Promise<{ project_id: string; tests: string[] } & Record<string, unknown>> {
  return request(`/api/v1/projects/${encodeURIComponent(projectId)}/impact${qs({ path })}`);
}

export function findSymbol(projectId: string, name: string): Promise<{ project_id: string; name: string; symbol: Record<string, unknown> }> {
  return request(`/api/v1/projects/${encodeURIComponent(projectId)}/intel2/symbols${qs({ name })}`);
}

export function findCallers(projectId: string, name: string): Promise<{ project_id: string; name: string; callers: unknown[] }> {
  return request(`/api/v1/projects/${encodeURIComponent(projectId)}/intel2/callers${qs({ name })}`);
}

export function whatBreaks(projectId: string, path: string): Promise<{ project_id: string } & Record<string, unknown>> {
  return request(`/api/v1/projects/${encodeURIComponent(projectId)}/intel2/breaks${qs({ path })}`);
}

/* ---------- knowledge (routers/knowledge.py) ---------- */

export function getTimeline(projectId: string, limit = 50): Promise<{ project_id: string; items: TimelineItem[] }> {
  return request(`/api/v1/projects/${encodeURIComponent(projectId)}/timeline${qs({ limit })}`);
}

export function getTrace(projectId: string, req?: string): Promise<{ project_id: string; graph: TraceGraph } & Record<string, unknown>> {
  return request(`/api/v1/projects/${encodeURIComponent(projectId)}/trace${qs({ req })}`);
}

export function seedTrace(projectId: string, items: Array<Record<string, unknown>>): Promise<{ project_id: string; seeded: number }> {
  return request(`/api/v1/projects/${encodeURIComponent(projectId)}/trace`, {
    method: "POST",
    body: JSON.stringify({ items }),
  });
}

export function listAdrs(projectId: string): Promise<{ project_id: string; items: Adr[] }> {
  return request(`/api/v1/projects/${encodeURIComponent(projectId)}/adrs`);
}

export function seedAdrs(projectId: string): Promise<{ project_id: string; items: Adr[] }> {
  return request(`/api/v1/projects/${encodeURIComponent(projectId)}/adrs/seed`, { method: "POST" });
}

export function createAdr(projectId: string, input: { title: string; context?: string; decision?: string; alternatives?: string; reasoning?: string; consequences?: string }): Promise<Adr> {
  return request<Adr>(`/api/v1/projects/${encodeURIComponent(projectId)}/adrs`, {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export function renderAdr(projectId: string, num: string): Promise<{ project_id: string; num: string; markdown: string }> {
  return request(`/api/v1/projects/${encodeURIComponent(projectId)}/adrs/${encodeURIComponent(num)}/markdown`);
}

export function getSbom(projectId: string): Promise<SbomDoc> {
  return request<SbomDoc>(`/api/v1/projects/${encodeURIComponent(projectId)}/sbom`);
}

export function listBuilds(projectId: string, limit = 50): Promise<{ project_id: string; items: BuildAttestation[] }> {
  return request(`/api/v1/projects/${encodeURIComponent(projectId)}/builds${qs({ limit })}`);
}

export function createBuild(projectId: string, input: { commit_sha?: string; toolchain?: string; artifact_hash?: string; meta?: Record<string, unknown> }): Promise<{ id: string; project_id: string }> {
  return request(`/api/v1/projects/${encodeURIComponent(projectId)}/builds`, {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export function getMemory(projectId: string, opts?: { scope?: string; key?: string; agent?: string }): Promise<{ project_id: string; items?: MemoryEntry[] } & Record<string, unknown>> {
  return request(`/api/v1/projects/${encodeURIComponent(projectId)}/memory${qs(opts)}`);
}

export function putMemory(projectId: string, input: { key: string; value: string; scope?: string; agent?: string }): Promise<MemoryEntry> {
  return request<MemoryEntry>(`/api/v1/projects/${encodeURIComponent(projectId)}/memory`, {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export function listVulns(projectId: string): Promise<{ project_id: string; items: Vuln[] }> {
  return request(`/api/v1/projects/${encodeURIComponent(projectId)}/vulns`);
}

export function setVulnStatus(projectId: string, iid: string, status: string): Promise<Vuln> {
  return request<Vuln>(`/api/v1/projects/${encodeURIComponent(projectId)}/vulns/${encodeURIComponent(iid)}/status`, {
    method: "POST",
    body: JSON.stringify({ status }),
  });
}

export function listIncidents(projectId: string): Promise<{ project_id: string; items: Incident[] }> {
  return request(`/api/v1/projects/${encodeURIComponent(projectId)}/incidents`);
}

export function createIncident(projectId: string, input: { title: string; severity?: string; evidence?: string }): Promise<Incident> {
  return request<Incident>(`/api/v1/projects/${encodeURIComponent(projectId)}/incidents`, {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export function incidentFromDeployment(projectId: string, deployment_id: string): Promise<Incident> {
  return request<Incident>(`/api/v1/projects/${encodeURIComponent(projectId)}/incidents/from-deployment`, {
    method: "POST",
    body: JSON.stringify({ deployment_id }),
  });
}

export function resolveIncident(projectId: string, iid: string, input: { diagnosis?: string; resolution?: string }): Promise<Incident> {
  return request<Incident>(`/api/v1/projects/${encodeURIComponent(projectId)}/incidents/${encodeURIComponent(iid)}/resolve`, {
    method: "POST",
    body: JSON.stringify(input),
  });
}

/* ---------- safety + system (routers/safety.py, routers/system.py) ---------- */

export function getRedactionCheck(org_id?: string): Promise<RedactionCheck> {
  return request<RedactionCheck>(`/api/v1/org/redaction-check${qs({ org_id })}`);
}

export function getSystemMetrics(): Promise<SystemMetrics> {
  return request<SystemMetrics>("/api/v1/metrics");
}

/** Best-effort Prometheus text scrape. No prom-text route exists in this
 *  backend cut — resolves to null on 404 so callers can fall back to
 *  {@link getSystemMetrics}. */
export async function getPromText(): Promise<string | null> {
  try {
    const res = await fetch(`${API_BASE}/api/v1/metrics/prom`, { headers: { ...authHeaders() } });
    if (!res.ok) return null;
    return await res.text();
  } catch {
    return null;
  }
}

/* ---------- export (GET .../export?format=zip, .../export/manifest) ---------- */

/** Export manifest fetch. Returns null on 404 (no generated workspace yet). */
export async function getExportManifest(projectId: string): Promise<Record<string, unknown> | null> {
  try {
    return await request<Record<string, unknown>>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/export/manifest`,
    );
  } catch (e) {
    if (e instanceof GenesisApiError && e.status === 404) return null;
    throw e;
  }
}

/** Project export ZIP download (blob). Throws GenesisApiError(404)
 *  when the project has no generated workspace yet. */
export async function downloadExportZip(projectId: string): Promise<Blob> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}/api/v1/projects/${encodeURIComponent(projectId)}/export?format=zip`, {
      headers: { ...authHeaders() },
    });
  } catch {
    throw new GenesisApiError(0, { code: "network_error", message: `Cannot reach API at ${API_BASE}.` });
  }
  if (!res.ok) {
    throw new GenesisApiError(res.status, { code: `http_${res.status}`, message: res.statusText });
  }
  return await res.blob();
}

/* ---------- v0.4: runtime ---------- */

export interface RuntimeProbe { ok: boolean; reason?: string; version?: string; skipped?: boolean }
export interface RuntimeStatus { selected: string; runtimes: Record<string, RuntimeProbe> }
export interface RuntimeRunResult {
  project_id: string; runtime: string; run_id: string; exit_code: number;
  stdout: string; stderr: string; timed_out: boolean;
  network: { mode: string }; usage: Record<string, unknown>;
}

export function getRuntimeStatus(): Promise<RuntimeStatus> {
  return request<RuntimeStatus>("/api/v1/runtime/status");
}

export function runInRuntime(projectId: string, input: {
  runtime?: string; cmd?: string[]; files?: Record<string, string>;
  image?: string; memory_mb?: number; timeout_s?: number;
  network?: { mode: string; hosts?: string[] };
}): Promise<RuntimeRunResult> {
  return request<RuntimeRunResult>(`/api/v1/projects/${encodeURIComponent(projectId)}/runtime/run`, {
    method: "POST", body: JSON.stringify(input),
  });
}

/* ---------- v0.4: secrets ---------- */

export interface SecretGrant { name: string; provider: string; scopes?: unknown; expires_at?: string }

export function listGrants(): Promise<{ items: SecretGrant[] }> {
  return request<{ items: SecretGrant[] }>("/api/v1/org/grants");
}

export function createGrant(input: { name: string; provider?: string; scopes?: unknown; ttl_s?: number }): Promise<SecretGrant> {
  return request<SecretGrant>("/api/v1/org/grants", { method: "POST", body: JSON.stringify(input) });
}

export function rotateGrant(name: string): Promise<SecretGrant> {
  return request<SecretGrant>(`/api/v1/org/grants/${encodeURIComponent(name)}/rotate`, { method: "POST" });
}

export function revokeGrant(name: string): Promise<void> {
  return request<void>(`/api/v1/org/grants/${encodeURIComponent(name)}/revoke`, { method: "POST" });
}

/* ---------- v0.4: cloud ---------- */

export interface CloudProviderInfo { ok: boolean; reason?: string; capabilities?: string[] }

export function listCloudProviders(): Promise<{ providers: Record<string, CloudProviderInfo> }> {
  return request<{ providers: Record<string, CloudProviderInfo> }>("/api/v1/cloud/providers");
}

export function cloudPlan(projectId: string, arch: Record<string, unknown>): Promise<Record<string, unknown>> {
  return request(`/api/v1/projects/${encodeURIComponent(projectId)}/cloud/plan`, {
    method: "POST", body: JSON.stringify({ arch }),
  });
}

export function cloudEstimate(projectId: string, arch: Record<string, unknown>): Promise<Record<string, unknown>> {
  return request(`/api/v1/projects/${encodeURIComponent(projectId)}/cloud/estimate`, {
    method: "POST", body: JSON.stringify({ arch }),
  });
}

export function cloudTerraform(projectId: string, arch: Record<string, unknown>): Promise<Record<string, unknown>> {
  return request(`/api/v1/projects/${encodeURIComponent(projectId)}/cloud/terraform`, {
    method: "POST", body: JSON.stringify({ arch }),
  });
}

/* ---------- v0.4: trust ---------- */

export function getTrustMatrix(): Promise<Record<string, unknown>> {
  return request<Record<string, unknown>>("/api/v1/trust/matrix");
}

export function trustCheck(input: { agent: string; action: string; context?: Record<string, unknown> }): Promise<Record<string, unknown>> {
  return request("/api/v1/trust/check", { method: "POST", body: JSON.stringify(input) });
}

export function trustScan(input: { text: string; source?: string }): Promise<Record<string, unknown>> {
  return request("/api/v1/trust/scan", { method: "POST", body: JSON.stringify(input) });
}

/* ---------- v0.4: repositories ---------- */

export interface Repository { id: string; provider: string; remote_url: string; default_branch: string }

export function listRepos(projectId: string): Promise<{ items: Repository[] }> {
  return request<{ items: Repository[] }>(`/api/v1/repos?project_id=${encodeURIComponent(projectId)}`);
}

export function createRepo(input: { project_id: string; provider?: string; remote_url?: string }): Promise<Repository> {
  return request<Repository>("/api/v1/repos", { method: "POST", body: JSON.stringify(input) });
}

export function detectLayout(projectId: string, path = ""): Promise<Record<string, unknown>> {
  return request(`/api/v1/repos/layout${qs({ project_id: projectId, path })}`);
}

export function reviewDiff(input: { project_id?: string; diff: string }): Promise<Record<string, unknown>> {
  return request("/api/v1/repos/review", { method: "POST", body: JSON.stringify(input) });
}

/* ---------- v0.4: prodops ---------- */

export interface Slo { id: string; name: string; availability: number; latency_p95_ms: number; error_rate: number }

export function listSlos(projectId: string): Promise<{ items: Slo[] }> {
  return request<{ items: Slo[] }>(`/api/v1/projects/${encodeURIComponent(projectId)}/slos`);
}

export function createSlo(projectId: string, input: { name: string; availability?: number; latency_p95_ms?: number; error_rate?: number }): Promise<Slo> {
  return request<Slo>(`/api/v1/projects/${encodeURIComponent(projectId)}/slos`, {
    method: "POST", body: JSON.stringify(input),
  });
}

export function listReleases(projectId: string): Promise<{ items: Record<string, unknown>[] }> {
  return request(`/api/v1/projects/${encodeURIComponent(projectId)}/releases`);
}

export function getDebt(projectId: string): Promise<Record<string, unknown>> {
  return request(`/api/v1/projects/${encodeURIComponent(projectId)}/debt`);
}

export function getHealthIndex(projectId: string): Promise<Record<string, unknown>> {
  return request(`/api/v1/projects/${encodeURIComponent(projectId)}/health-index`);
}

export function getQuotas(projectId: string): Promise<{ items: Record<string, unknown>[] }> {
  return request(`/api/v1/projects/${encodeURIComponent(projectId)}/quotas`);
}

export function riskScore(projectId: string, change: Record<string, unknown>): Promise<Record<string, unknown>> {
  return request(`/api/v1/projects/${encodeURIComponent(projectId)}/risk-score`, {
    method: "POST", body: JSON.stringify({ change }),
  });
}
