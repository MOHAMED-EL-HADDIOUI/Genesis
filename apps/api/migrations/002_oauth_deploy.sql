-- 002: OAuth account links + deployment strategy rollout columns.
CREATE TABLE IF NOT EXISTS oauth_accounts (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL,
  user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  provider TEXT NOT NULL,
  provider_sub TEXT NOT NULL,
  email TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  UNIQUE(provider, provider_sub)
);
CREATE INDEX IF NOT EXISTS idx_oauth_user ON oauth_accounts(user_id);
ALTER TABLE deployments ADD COLUMN strategy TEXT NOT NULL DEFAULT 'rolling';
ALTER TABLE deployments ADD COLUMN traffic_pct INTEGER NOT NULL DEFAULT 100;
ALTER TABLE deployments ADD COLUMN health_url TEXT NOT NULL DEFAULT '';
ALTER TABLE deployments ADD COLUMN promoted_from TEXT NOT NULL DEFAULT '';
