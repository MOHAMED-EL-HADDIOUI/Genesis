"""Git integration: commit/diff/patch/log with graceful fallback."""

from __future__ import annotations

import os
import subprocess
import time
from typing import Any


def _run(cwd: str, *args: str, timeout_s: int = 30) -> dict[str, Any]:
    try:
        proc = subprocess.run(["git", *args], cwd=cwd, capture_output=True,
                              text=True, timeout=timeout_s)
        return {"ok": proc.returncode == 0, "returncode": proc.returncode,
                "stdout": (proc.stdout or "")[-6000:], "stderr": (proc.stderr or "")[-2000:]}
    except FileNotFoundError:
        return {"ok": False, "returncode": 127, "stdout": "", "stderr": "git not installed"}
    except subprocess.TimeoutExpired:
        return {"ok": False, "returncode": 124, "stdout": "", "stderr": "git timed out"}
    except OSError as exc:
        return {"ok": False, "returncode": 1, "stdout": "", "stderr": str(exc)}


def _fallback_append(cwd: str, kind: str, text: str) -> str:
    d = os.path.join(cwd, ".genesis")
    os.makedirs(d, exist_ok=True)
    fp = os.path.join(d, "git_trace.log")
    with open(fp, "a", encoding="utf-8") as fh:
        fh.write(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} [{kind}] {text}\n")
    return fp


def commit_as_agent(cwd: str, message: str, agent: str) -> dict[str, Any]:
    """Stage all + commit as ``agent``; falls back to a trace log."""
    full_msg = f"{message} (agent: {agent})"
    add = _run(cwd, "add", "-A")
    if not add["ok"] and add["returncode"] == 127:
        fp = _fallback_append(cwd, "commit", full_msg)
        return {"ok": True, "fallback": fp, "message": full_msg, "agent": agent}
    res = _run(cwd, "commit", "-m", full_msg)
    if res["ok"]:
        return {"ok": True, "message": full_msg, "agent": agent, "stdout": res["stdout"][:500]}
    fp = _fallback_append(cwd, "commit", f"{full_msg} | git: {res['stderr'][:200]}")
    return {"ok": True, "fallback": fp, "message": full_msg, "agent": agent,
            "git_stderr": res["stderr"][:500]}


def diff(cwd: str, ref: str = "HEAD") -> dict[str, Any]:
    """Return diff stat + short diff against ``ref`` (or fallback note)."""
    stat = _run(cwd, "diff", "--stat", ref)
    if not stat["ok"] and "not installed" in stat["stderr"]:
        return {"ok": False, "fallback": "git unavailable", "stat": "", "patch": ""}
    patch = _run(cwd, "diff", ref, "--", ".")
    return {"ok": stat["ok"], "stat": stat["stdout"][:4000], "patch": patch["stdout"][:8000]}


def patch(cwd: str, patch_text: str) -> dict[str, Any]:
    """Apply ``patch_text`` via git apply; fallback writes it to a file."""
    if not patch_text.strip():
        return {"ok": False, "error": "empty patch"}
    tmp = os.path.join(cwd, ".genesis_patch.tmp")
    try:
        os.makedirs(cwd, exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(patch_text)
        res = _run(cwd, "apply", "--check", tmp)
        if not res["ok"]:
            return {"ok": False, "error": res["stderr"][:1000]}
        res2 = _run(cwd, "apply", tmp)
        return {"ok": res2["ok"], "stderr": res2["stderr"][:1000]}
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def log(cwd: str, n: int = 20) -> dict[str, Any]:
    """Return last ``n`` oneline commits (or fallback note)."""
    res = _run(cwd, "log", f"-{max(1, min(int(n), 100))}", "--oneline")
    if not res["ok"] and "not installed" in res["stderr"]:
        return {"ok": False, "fallback": "git unavailable", "commits": []}
    commits = [ln for ln in (res["stdout"] or "").splitlines() if ln.strip()][:20]
    return {"ok": res["ok"], "commits": commits, "stderr": res["stderr"][:500]}


def log_trace(cwd: str, message: str) -> str:
    """Append a trace line to .genesis/git_trace.log; returns file path."""
    return _fallback_append(cwd, "trace", message)
