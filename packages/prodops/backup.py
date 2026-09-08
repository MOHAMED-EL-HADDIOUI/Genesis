"""Zip backups with sha256 + restore verification. Stdlib only."""

from __future__ import annotations

import hashlib
import os
import sqlite3
import tempfile
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _ensure(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS backups ("
        " id TEXT PRIMARY KEY, org_id TEXT NOT NULL,"
        " kind TEXT NOT NULL DEFAULT 'database', path TEXT NOT NULL DEFAULT '',"
        " size_bytes INTEGER NOT NULL DEFAULT 0, sha256 TEXT NOT NULL DEFAULT '',"
        " status TEXT NOT NULL DEFAULT 'ok',"
        " verified_at TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL)"
    )


def _row(d: Any) -> dict[str, Any]:
    return dict(d) if isinstance(d, dict) else {k: d[k] for k in d.keys()}


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _backup_dir() -> str:
    base = os.environ.get("GENESIS_BACKUP_DIR") or os.path.join(
        tempfile.gettempdir(), "genesis_backups")
    os.makedirs(base, exist_ok=True)
    return base


def backup_paths(conn: sqlite3.Connection, org_id: str,
                 files: list[dict[str, str]],
                 kind: str = "database",
                 db_path: str | None = None) -> dict[str, Any]:
    """Zip ``files`` ([{path, content}]) plus optional ``db_path`` file.

    Writes the zip under the backup dir, records sha256 + size in the
    ``backups`` table, returns the row.
    """
    _ensure(conn)
    bid = uuid.uuid4().hex
    zip_path = os.path.join(_backup_dir(), f"backup-{bid}.zip")
    items = [f for f in (files or []) if isinstance(f, dict)]
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for item in items:
            name = str(item.get("path") or "unnamed").replace("\\", "/").lstrip("/")
            zf.writestr(name or "unnamed", str(item.get("content") or ""))
        if db_path and os.path.isfile(str(db_path)):
            zf.write(str(db_path), arcname="_db_snapshot" + Path(str(db_path)).suffix)
    digest = _sha256(zip_path)
    size = os.path.getsize(zip_path)
    row = {"id": bid, "org_id": org_id, "kind": str(kind or "database")[:60],
           "path": zip_path, "size_bytes": size, "sha256": digest,
           "status": "ok", "verified_at": "", "created_at": _now()}
    conn.execute(
        "INSERT INTO backups(id, org_id, kind, path, size_bytes, sha256,"
        " status, verified_at, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        tuple(row[k] for k in ("id", "org_id", "kind", "path", "size_bytes",
                               "sha256", "status", "verified_at",
                               "created_at")),
    )
    return row


def restore_test(conn: sqlite3.Connection, backup_id: str,
                 dest: str | None = None) -> dict[str, Any]:
    """Unzip ``backup_id`` into ``dest`` and verify integrity.

    Re-hashes the stored zip against the recorded sha256, extracts, and
    stamps ``verified_at``. Returns ``{backup_id, dest, files, verified_at}``.
    """
    _ensure(conn)
    r = conn.execute("SELECT * FROM backups WHERE id = ?",
                     (backup_id,)).fetchone()
    if r is None:
        raise LookupError(f"backup {backup_id} not found")
    row = _row(r)
    zpath = str(row.get("path") or "")
    if not zpath or not os.path.isfile(zpath):
        raise FileNotFoundError(f"backup archive missing: {zpath}")
    actual = _sha256(zpath)
    if actual != str(row.get("sha256") or ""):
        raise ValueError("backup integrity check failed: sha256 mismatch")
    out = dest or tempfile.mkdtemp(prefix="genesis-restore-")
    os.makedirs(out, exist_ok=True)
    names: list[str] = []
    with zipfile.ZipFile(zpath, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            target = os.path.realpath(os.path.join(out, info.filename))
            if not target.startswith(os.path.realpath(out)):
                continue  # skip zip-slip entries
            zf.extract(info, out)
            names.append(info.filename)
    verified = _now()
    conn.execute("UPDATE backups SET verified_at = ?, status = 'verified'"
                 " WHERE id = ?", (verified, backup_id))
    return {"backup_id": backup_id, "dest": out, "files": names,
            "verified_at": verified, "sha256": actual}


def report(conn: sqlite3.Connection,
           org_id: str | None = None) -> dict[str, Any]:
    """Aggregate backup inventory (counts, bytes, verified share)."""
    _ensure(conn)
    if org_id:
        rows = conn.execute("SELECT * FROM backups WHERE org_id = ?",
                            (org_id,)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM backups").fetchall()
    items = [_row(r) for r in rows]
    verified = sum(1 for i in items if i.get("verified_at"))
    return {"total": len(items),
            "verified": verified,
            "total_bytes": sum(int(i.get("size_bytes") or 0) for i in items),
            "items": [{"id": i["id"], "kind": i.get("kind"),
                       "size_bytes": i.get("size_bytes"),
                       "verified_at": i.get("verified_at") or "",
                       "created_at": i.get("created_at") or ""}
                      for i in items]}
