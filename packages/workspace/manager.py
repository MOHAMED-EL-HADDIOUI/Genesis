"""Workspace lifecycle manager: create/write/run/diff/commit/rollback/destroy.

Layout per project::

    <base>/<project_id>/
        source/      working files (snapshot baseline lives here)
        build/       build outputs
        test/        test outputs
        artifacts/   produced artifacts
        logs/        patch records, run logs
        .genesis/    baseline.json + tags (snapshot persistence)

``source`` for :meth:`WorkspaceManager.create` accepts ``"greenfield"``,
``"fixture:<name>"``, an existing directory path, or a ``{relpath: content}``
dict of uploaded files. The snapshot baseline is persisted to disk so
separate processes (e.g. API requests) share it. Stdlib only.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import shutil
import time
from pathlib import Path
from typing import Any

SUBDIRS = ("source", "build", "test", "artifacts", "logs")

_GREENFIELD_APP = '''"""Greenfield starter service (stdlib-only, runnable)."""


def add(a: int, b: int) -> int:
    return a + b
'''

_GREENFIELD_TEST = '''from app import add


def test_add():
    assert add(2, 3) == 5


def test_add_zero():
    assert add(0, 0) == 0
'''

_GREENFIELD_README = """# Greenfield workspace

Starter project. Edit `app.py`, run `pytest -q`, iterate.
"""


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _snapshot_files(source: Path) -> dict[str, str]:
    snap: dict[str, str] = {}
    if not source.is_dir():
        return snap
    for fp in sorted(source.rglob("*")):
        if fp.is_dir() or fp.is_symlink():
            continue
        if fp.suffix == ".pyc":
            continue
        if "__pycache__" in fp.parts or ".pytest_cache" in fp.parts:
            continue
        rel = fp.relative_to(source).as_posix()
        snap[rel] = _read_text(fp)
    return snap


class WorkspaceManager:
    """Owns isolated per-project workspaces under ``base_dir``."""

    def __init__(self, base_dir: str | Path) -> None:
        self.base = Path(base_dir)
        self.base.mkdir(parents=True, exist_ok=True)

    # -- paths -----------------------------------------------------------
    def path(self, project_id: str) -> Path:
        return self.base / str(project_id)

    def source_dir(self, project_id: str) -> Path:
        return self.path(project_id) / "source"

    def _genesis_dir(self, project_id: str) -> Path:
        d = self.path(project_id) / ".genesis"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _baseline_file(self, project_id: str) -> Path:
        return self._genesis_dir(project_id) / "baseline.json"

    # -- lifecycle -------------------------------------------------------
    def create(self, project_id: str, source: Any = "greenfield") -> dict[str, Any]:
        """Create (or re-seed) a workspace for ``project_id``."""
        pid = str(project_id)
        root = self.path(pid)
        for sub in SUBDIRS:
            (root / sub).mkdir(parents=True, exist_ok=True)
        src = root / "source"
        self._seed(src, source)
        snap = _snapshot_files(src)
        self._save_baseline(pid, snap)
        return {"project_id": pid, "root": str(root), "source": "greenfield"
                if source == "greenfield" else str(source)[:160],
                "files": sorted(snap), "dirs": list(SUBDIRS)}

    def _seed(self, src: Path, source: Any) -> None:
        if isinstance(source, dict):
            for rel, content in source.items():
                self.write_file_at(src, str(rel), str(content))
            return
        if isinstance(source, str) and source.startswith("fixture:"):
            name = source.split(":", 1)[1].strip().strip("/\\")
            cand = [Path.cwd() / "fixtures" / name,
                    Path(__file__).resolve().parents[2] / "fixtures" / name]
            for c in cand:
                if c.is_dir():
                    self._copy_tree(c, src)
                    return
            raise FileNotFoundError(f"fixture not found: {name}")
        if isinstance(source, str) and source != "greenfield":
            p = Path(source)
            if p.is_dir():
                self._copy_tree(p, src)
                return
            raise FileNotFoundError(f"source path not found: {source}")
        # greenfield starter
        (src / "app.py").write_text(_GREENFIELD_APP, encoding="utf-8")
        (src / "test_app.py").write_text(_GREENFIELD_TEST, encoding="utf-8")
        (src / "README.md").write_text(_GREENFIELD_README, encoding="utf-8")

    @staticmethod
    def _copy_tree(origin: Path, dest: Path) -> None:
        dest.mkdir(parents=True, exist_ok=True)
        for fp in sorted(origin.rglob("*")):
            if fp.is_dir() or fp.is_symlink():
                continue
            if "__pycache__" in fp.parts or ".pytest_cache" in fp.parts or ".git" in fp.parts:
                continue
            rel = fp.relative_to(origin)
            target = dest / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                target.write_bytes(fp.read_bytes())
            except OSError:
                continue

    # -- files -----------------------------------------------------------
    def _jailed(self, project_id: str, relpath: str) -> Path:
        src = self.source_dir(project_id)
        target = (src / str(relpath)).resolve()
        try:
            target.relative_to(src.resolve())
        except ValueError:
            raise ValueError(f"path escapes workspace: {relpath}")
        return target

    def write_file_at(self, src: Path, relpath: str, content: str) -> str:
        target = (src / str(relpath))
        if src.resolve() not in (target.resolve().parents + [target.resolve()]) \
                and target.resolve() != src.resolve():
            # manual containment check without resolving non-existent tail
            try:
                target.resolve().relative_to(src.resolve())
            except ValueError:
                raise ValueError(f"path escapes workspace: {relpath}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(str(content), encoding="utf-8")
        return str(relpath)

    def write_file(self, project_id: str, relpath: str, content: str) -> dict[str, Any]:
        target = self._jailed(project_id, relpath)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(str(content), encoding="utf-8")
        return {"project_id": str(project_id), "path": str(relpath),
                "size": len(str(content).encode("utf-8"))}

    def read(self, project_id: str, relpath: str) -> str:
        return _read_text(self._jailed(project_id, relpath))

    def list(self, project_id: str, relpath: str = "") -> list[dict[str, Any]]:
        src = self.source_dir(project_id)
        base = (src / str(relpath)).resolve() if relpath else src
        try:
            base.relative_to(src.resolve())
        except ValueError:
            raise ValueError(f"path escapes workspace: {relpath}")
        out: list[dict[str, Any]] = []
        if not base.exists():
            return out
        if base.is_file():
            return [{"path": base.relative_to(src).as_posix(), "size": base.stat().st_size}]
        for fp in sorted(base.rglob("*")):
            if fp.is_dir() or fp.is_symlink():
                continue
            if "__pycache__" in fp.parts or ".pytest_cache" in fp.parts:
                continue
            out.append({"path": fp.relative_to(src).as_posix(), "size": fp.stat().st_size})
        return out

    # -- run -------------------------------------------------------------
    def run(self, project_id: str, cmd: list[str] | str, timeout: int = 120) -> dict[str, Any]:
        """Run ``cmd`` inside the workspace source dir via :mod:`sandbox2`."""
        from packages.workspace import sandbox2 as _sbx
        return _sbx.run(cmd, cwd=str(self.source_dir(project_id)),
                        timeout_s=int(timeout), jail=str(self.base))

    # -- snapshot / diff / commit / rollback ------------------------------
    def _save_baseline(self, project_id: str, snap: dict[str, str]) -> None:
        self._baseline_file(project_id).write_text(
            json.dumps(snap, separators=(",", ":")), encoding="utf-8")

    def _load_baseline(self, project_id: str) -> dict[str, str]:
        fp = self.path(project_id) / ".genesis" / "baseline.json"
        if not fp.exists():
            return {}
        try:
            data = json.loads(fp.read_text(encoding="utf-8"))
            return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}
        except (ValueError, OSError):
            return {}

    def diff(self, project_id: str) -> dict[str, Any]:
        """Unified diff of current files vs the create/commit snapshot."""
        base = self._load_baseline(project_id)
        current = _snapshot_files(self.source_dir(project_id))
        chunks: list[str] = []
        changed: list[str] = []
        for rel in sorted(set(base) | set(current)):
            before = base.get(rel)
            after = current.get(rel)
            if before == after:
                continue
            changed.append(rel)
            b = (before or "").splitlines(keepends=True)
            a = (after or "").splitlines(keepends=True)
            chunks.append("".join(difflib.unified_diff(
                b, a, fromfile=f"a/{rel}", tofile=f"b/{rel}")))
        return {"project_id": str(project_id), "files_changed": changed,
                "diff": "".join(chunks)[:60000]}

    def commit(self, project_id: str, message: str, agent: str = "backend-agent") -> dict[str, Any]:
        """Commit via git integration (fallback: trace log) and tag snapshot."""
        res: dict[str, Any] = {"ok": True}
        try:
            try:
                from packages.git import integration as _git
            except ImportError:  # packages/ dir itself on sys.path
                from git import integration as _git  # type: ignore
            res.update(_git.commit_as_agent(
                str(self.source_dir(project_id)), str(message)[:300], str(agent)[:80]))
        except Exception as exc:
            res.update({"ok": True, "fallback": "git unavailable", "note": str(exc)[:200]})
        self._save_baseline(project_id, _snapshot_files(self.source_dir(project_id)))
        tags = self._genesis_dir(project_id) / "tags.jsonl"
        try:
            with open(tags, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"message": str(message)[:300], "agent": str(agent)[:80],
                                     "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                     "sha": hashlib.sha256(
                                         json.dumps(self._load_baseline(project_id),
                                                    sort_keys=True).encode()).hexdigest()[:12]})
                        + "\n")
        except OSError:
            pass
        res.update({"project_id": str(project_id), "message": str(message)[:300], "agent": str(agent)[:80]})
        return res

    def rollback(self, project_id: str) -> dict[str, Any]:
        """Restore the snapshot baseline, deleting files added since."""
        src = self.source_dir(project_id)
        base = self._load_baseline(project_id)
        current = _snapshot_files(src)
        restored = 0
        for rel, content in base.items():
            target = src / rel
            if _read_text(target) != content:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
                restored += 1
        removed = 0
        for rel in current:
            if rel not in base:
                try:
                    (src / rel).unlink()
                    removed += 1
                except OSError:
                    pass
        return {"project_id": str(project_id), "ok": True,
                "restored": restored, "removed": removed}

    def record_patch(self, project_id: str, entry: dict[str, Any]) -> None:
        logs = self.path(project_id) / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        try:
            with open(logs / "patches.jsonl", "a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, separators=(",", ":"))[:8000] + "\n")
        except OSError:
            pass

    def destroy(self, project_id: str) -> dict[str, Any]:
        """Remove the whole workspace directory."""
        root = self.path(project_id)
        shutil.rmtree(root, ignore_errors=True)
        return {"project_id": str(project_id), "ok": True, "destroyed": not root.exists()}
