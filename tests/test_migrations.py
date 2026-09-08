"""Migration safety (§57): additive-only, idempotent, backup/restore roundtrip."""
import re
import shutil
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

MIGRATIONS = ROOT / "apps" / "api" / "migrations"

DESTRUCTIVE = re.compile(r"^\s*DROP\s+(TABLE|COLUMN)\b", re.IGNORECASE | re.MULTILINE)


def test_migrations_are_additive_only():
    """No migration may destroy data: forbid DROP TABLE/COLUMN."""
    sqls = sorted(MIGRATIONS.glob("*.sql"))
    assert len(sqls) >= 5, [p.name for p in sqls]
    for path in sqls:
        text = path.read_text(encoding="utf-8")
        assert not DESTRUCTIVE.search(text), f"{path.name} contains destructive DDL"


def test_migrations_apply_cleanly_and_idempotently(tmp_path, monkeypatch):
    """Fresh DB gets all tables; re-running init is a no-op."""
    db_file = tmp_path / "mig.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("GENESIS_DB", str(db_file))
    sys.path.insert(0, str(ROOT / "apps" / "api"))
    from genesis_api import db as dbmod
    dbmod.init_db()
    dbmod.init_db()  # idempotent
    conn = sqlite3.connect(db_file)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for need in ("wf_tasks", "approvals", "incidents", "repositories", "slos",
                 "releases", "quotas", "runtime_runs", "oauth_accounts", "deployments"):
        assert need in tables, need
    cols = [r[1] for r in conn.execute("PRAGMA table_info(deployments)")]
    assert "strategy" in cols and "traffic_pct" in cols
    applied = [r[0] for r in conn.execute("SELECT version FROM schema_migrations ORDER BY version")]
    assert applied == sorted(applied) and len(applied) >= 5
    conn.close()


def test_backup_restore_roundtrip(tmp_path, monkeypatch):
    """Backup procedure: copy DB file, restore, verify integrity."""
    db_file = tmp_path / "live.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("GENESIS_DB", str(db_file))
    sys.path.insert(0, str(ROOT / "apps" / "api"))
    from genesis_api import db as dbmod
    dbmod.init_db()
    with dbmod.get_db() as conn:
        conn.execute("INSERT INTO orgs(id, name, slug, plan, created_at, updated_at)"
                     " VALUES ('o1','n','s','free','t','t')")
    backup = tmp_path / "backup.db"
    shutil.copy2(db_file, backup)
    restored = tmp_path / "restored.db"
    shutil.copy2(backup, restored)
    conn = sqlite3.connect(restored)
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert conn.execute("SELECT COUNT(*) FROM orgs").fetchone()[0] == 1
    conn.close()
