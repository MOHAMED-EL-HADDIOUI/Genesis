-- 004: v0.4 production autonomy. Additive only.
CREATE TABLE IF NOT EXISTS repositories (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL,
  project_id TEXT NOT NULL DEFAULT '',
  provider TEXT NOT NULL DEFAULT 'local',
  remote_url TEXT NOT NULL DEFAULT '',
  default_branch TEXT NOT NULL DEFAULT 'main',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS repo_links (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL,
  project_id TEXT NOT NULL DEFAULT '',
  repo_id TEXT NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
  path_prefix TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL DEFAULT 'service',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS review_comments (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL,
  project_id TEXT NOT NULL DEFAULT '',
  pr_ref TEXT NOT NULL DEFAULT '',
  file TEXT NOT NULL DEFAULT '',
  line INTEGER NOT NULL DEFAULT 0,
  body TEXT NOT NULL DEFAULT '',
  severity TEXT NOT NULL DEFAULT 'info',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS webhooks (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL,
  provider TEXT NOT NULL DEFAULT 'github',
  repo_id TEXT NOT NULL DEFAULT '',
  event TEXT NOT NULL DEFAULT 'push',
  delivery_id TEXT NOT NULL DEFAULT '',
  payload_json TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'received',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS slos (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL,
  project_id TEXT NOT NULL DEFAULT '',
  name TEXT NOT NULL DEFAULT '',
  availability REAL NOT NULL DEFAULT 99.9,
  latency_p95_ms REAL NOT NULL DEFAULT 500,
  error_rate REAL NOT NULL DEFAULT 0.01,
  window TEXT NOT NULL DEFAULT '30d',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS releases (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  version TEXT NOT NULL DEFAULT 'v0.0.0',
  changelog TEXT NOT NULL DEFAULT '',
  evidence_json TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'draft',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS secret_grants (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL,
  name TEXT NOT NULL DEFAULT '',
  provider TEXT NOT NULL DEFAULT 'env',
  ref TEXT NOT NULL DEFAULT '',
  scopes_json TEXT NOT NULL DEFAULT '{}',
  expires_at TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  rotated_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS quotas (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL,
  project_id TEXT NOT NULL DEFAULT '',
  scope TEXT NOT NULL DEFAULT 'project',
  kind TEXT NOT NULL DEFAULT 'llm',
  limit_value REAL NOT NULL DEFAULT 0,
  used_value REAL NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runtime_runs (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL,
  project_id TEXT NOT NULL DEFAULT '',
  runtime TEXT NOT NULL DEFAULT 'local',
  image TEXT NOT NULL DEFAULT '',
  cmd TEXT NOT NULL DEFAULT '',
  limits_json TEXT NOT NULL DEFAULT '{}',
  network_mode TEXT NOT NULL DEFAULT 'disabled',
  status TEXT NOT NULL DEFAULT 'ok',
  exit_code INTEGER NOT NULL DEFAULT 0,
  usage_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS canary_checks (
  id TEXT PRIMARY KEY,
  deployment_id TEXT NOT NULL REFERENCES deployments(id) ON DELETE CASCADE,
  step_pct INTEGER NOT NULL DEFAULT 10,
  error_rate REAL NOT NULL DEFAULT 0,
  latency_p95 REAL NOT NULL DEFAULT 0,
  verdict TEXT NOT NULL DEFAULT 'pass',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS backups (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'database',
  path TEXT NOT NULL DEFAULT '',
  size_bytes INTEGER NOT NULL DEFAULT 0,
  sha256 TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'ok',
  verified_at TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS postmortems (
  incident_id TEXT PRIMARY KEY REFERENCES incidents(id) ON DELETE CASCADE,
  doc TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS approval_votes (
  id TEXT PRIMARY KEY,
  approval_id TEXT NOT NULL REFERENCES approvals(id) ON DELETE CASCADE,
  approver TEXT NOT NULL DEFAULT '',
  decision TEXT NOT NULL DEFAULT 'pending',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS quality_scores (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL DEFAULT '',
  agent TEXT NOT NULL DEFAULT '',
  window TEXT NOT NULL DEFAULT '30d',
  score_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);
ALTER TABLE approvals ADD COLUMN quorum INTEGER NOT NULL DEFAULT 1;
ALTER TABLE projects ADD COLUMN lifecycle TEXT NOT NULL DEFAULT 'development';
CREATE INDEX IF NOT EXISTS idx_repos_proj ON repositories(project_id);
CREATE INDEX IF NOT EXISTS idx_releases_proj ON releases(project_id);
CREATE INDEX IF NOT EXISTS idx_runtime_proj ON runtime_runs(project_id);
CREATE INDEX IF NOT EXISTS idx_canary_dep ON canary_checks(deployment_id);
CREATE INDEX IF NOT EXISTS idx_quotas_scope ON quotas(org_id, scope, kind);
