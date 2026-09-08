-- 005: runtime accounting network JSON (record_runtime_run compatibility).
ALTER TABLE runtime_runs ADD COLUMN network_json TEXT NOT NULL DEFAULT '{}';
