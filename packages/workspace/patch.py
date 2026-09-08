"""Unified-diff generation + size-guarded apply for workspaces (stdlib only).

:func:`make_patch` builds a diff plus content hashes; :func:`apply_patch`
parses ``---``/``+++`` file sections and ``@@`` hunks and applies them with
context verification. Patches larger than ``max_files``/``max_lines`` are
rejected with ``approval_required=True`` instead of being applied.
"""

from __future__ import annotations

import difflib
import hashlib
import re
import time
from pathlib import Path
from typing import Any

_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def make_patch(before: str, after: str, path: str) -> dict[str, str]:
    """Build ``{diff, before_hash, after_hash}`` for one file."""
    diff = "".join(difflib.unified_diff(
        str(before).splitlines(keepends=True), str(after).splitlines(keepends=True),
        fromfile=f"a/{path}", tofile=f"b/{path}"))
    return {"diff": diff, "before_hash": _sha(str(before)), "after_hash": _sha(str(after))}


def _strip_prefix(p: str) -> str:
    p = p.strip().strip('"')
    if p.startswith(("a/", "b/")):
        return p[2:]
    return p


def _split_sections(diff_text: str) -> list[dict[str, Any]]:
    sections: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for raw in str(diff_text or "").splitlines():
        if raw.startswith("--- "):
            current = {"old": _strip_prefix(raw[4:]), "new": None, "body": []}
            sections.append(current)
        elif raw.startswith("+++ ") and current is not None and current["new"] is None:
            current["new"] = _strip_prefix(raw[4:])
        elif current is not None and current["new"] is not None:
            if raw.startswith("diff ") or raw.startswith("index "):
                continue
            current["body"].append(raw)
    return [s for s in sections if s.get("new") is not None]


def _parse_hunks(body: list[str]) -> list[dict[str, Any]]:
    hunks: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    for line in body:
        m = _HUNK_RE.match(line)
        if m:
            old_start = int(m.group(1))
            cur = {"old_start": old_start, "lines": []}
            hunks.append(cur)
            continue
        if cur is None:
            continue
        if line.startswith(("+", "-", " ")) or line == "":
            cur["lines"].append(line if line else " ")
        elif line.startswith("\\"):
            continue
    return hunks


def _apply_to_lines(old_lines: list[str], hunks: list[dict[str, Any]]) -> list[str]:
    out: list[str] = []
    oi = 0  # 0-based cursor into old_lines
    for h in hunks:
        head = h["old_start"] - 1
        if head < oi:
            raise ValueError("overlapping hunks")
        out.extend(old_lines[oi:head])
        oi = head
        for hline in h["lines"]:
            kind, text = hline[0], hline[1:]
            if kind == " ":
                if oi >= len(old_lines) or old_lines[oi].rstrip("\n") != text.rstrip("\n"):
                    raise ValueError("context mismatch while applying patch")
                out.append(old_lines[oi])
                oi += 1
            elif kind == "-":
                if oi >= len(old_lines) or old_lines[oi].rstrip("\n") != text.rstrip("\n"):
                    raise ValueError("removal mismatch while applying patch")
                oi += 1
            elif kind == "+":
                out.append(text + ("" if text.endswith("\n") else "\n"))
    out.extend(old_lines[oi:])
    return out


def _workspace_source(workspace: Any) -> tuple[Path, Any]:
    """Return (source_dir, manager-or-None) for a manager object or path."""
    root = getattr(workspace, "source_dir", None)
    if callable(root):
        return None, workspace  # manager with project binding handled by caller
    base = getattr(workspace, "root", None) or getattr(workspace, "base", None)
    if base is not None:
        return Path(str(base)), workspace
    return Path(str(workspace)), None


def apply_patch(
    workspace: Any,
    diff_text: str,
    max_files: int = 20,
    max_lines: int = 500,
    agent: str = "",
    task: str = "",
    reason: str = "",
    project_id: str = "",
) -> dict[str, Any]:
    """Apply a unified diff inside a workspace with size guards.

    ``workspace`` may be a ``WorkspaceManager`` + ``project_id`` pair (pass
    ``project_id``), a manager bound object exposing ``_jailed``, or a plain
    directory path. Returns ``{ok, files, lines, ...}``; oversized patches
    return ``{ok: False, approval_required: True, ...}`` without touching disk.
    """
    if not str(diff_text or "").strip():
        return {"ok": False, "error": "empty patch"}
    sections = _split_sections(diff_text)
    if not sections:
        return {"ok": False, "error": "no parsable file sections"}
    files = sum(1 for s in sections if s["new"] not in ("/dev/null", "dev/null"))
    lines = sum(1 for s in sections for ln in s["body"]
                if ln.startswith(("+", "-")) and not ln.startswith(("+++", "---")))
    if files > max_files or lines > max_lines:
        return {"ok": False, "approval_required": True, "files": files, "lines": lines,
                "error": f"patch too large ({files} files, {lines} lines); needs approval"}

    # Resolve source dir + recorder.
    src: Path
    manager = None
    if project_id and hasattr(workspace, "source_dir"):
        src = workspace.source_dir(project_id)
        manager = workspace
    else:
        src, manager = _workspace_source(workspace)
        if src is None:  # pragma: no cover - defensive
            return {"ok": False, "error": "unresolvable workspace"}
    src.mkdir(parents=True, exist_ok=True)
    src_resolved = src.resolve()

    applied: list[str] = []
    try:
        for sec in sections:
            old, new = sec["old"], sec["new"]
            if old in ("/dev/null", "dev/null"):
                rel = new
                target = (src / rel).resolve()
                try:
                    target.relative_to(src_resolved)
                except ValueError:
                    return {"ok": False, "error": f"path escapes workspace: {rel}"}
                added = [ln[1:] for ln in sec["body"] if ln.startswith("+")]
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("\n".join(added) + ("\n" if added else ""),
                                  encoding="utf-8")
                applied.append(rel)
                continue
            if new in ("/dev/null", "dev/null"):
                rel = old
                target = (src / rel).resolve()
                try:
                    target.relative_to(src_resolved)
                    if target.is_file():
                        target.unlink()
                except ValueError:
                    return {"ok": False, "error": f"path escapes workspace: {rel}"}
                applied.append(rel + " (deleted)")
                continue
            rel = new
            target = (src / rel).resolve()
            try:
                target.relative_to(src_resolved)
            except ValueError:
                return {"ok": False, "error": f"path escapes workspace: {rel}"}
            current = target.read_text(encoding="utf-8", errors="replace") if target.exists() else ""
            hunks = _parse_hunks(sec["body"])
            if not hunks:
                return {"ok": False, "error": f"no hunks for {rel}"}
            new_lines = _apply_to_lines(current.splitlines(keepends=True), hunks)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("".join(new_lines), encoding="utf-8")
            applied.append(rel)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)[:300], "applied": applied}

    entry = {"agent": str(agent)[:80], "task": str(task)[:200], "reason": str(reason)[:500],
             "files": applied, "lines": lines,
             "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    try:
        if manager is not None and project_id and hasattr(manager, "record_patch"):
            manager.record_patch(project_id, entry)
        else:
            logs = src.parent / "logs"
            logs.mkdir(parents=True, exist_ok=True)
            import json as _json
            with open(logs / "patches.jsonl", "a", encoding="utf-8") as fh:
                fh.write(_json.dumps(entry)[:8000] + "\n")
    except OSError:
        pass
    return {"ok": True, "files": applied, "lines": lines}
