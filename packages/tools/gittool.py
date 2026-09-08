"""Git CLI wrapper with graceful fallback to a file log."""

from __future__ import annotations

import os
import subprocess
import time
from typing import Any

from .base import Tool, ToolLogger


def _git(cwd: str, *args: str, timeout_s: int = 30) -> dict[str, Any]:
    try:
        proc = subprocess.run(["git", *args], cwd=cwd, capture_output=True,
                              text=True, timeout=timeout_s)
        return {"ok": proc.returncode == 0, "returncode": proc.returncode,
                "stdout": (proc.stdout or "")[-4000:], "stderr": (proc.stderr or "")[-2000:]}
    except FileNotFoundError:
        return {"ok": False, "returncode": 127, "stdout": "", "stderr": "git not installed"}
    except subprocess.TimeoutExpired:
        return {"ok": False, "returncode": 124, "stdout": "", "stderr": "git timed out"}


def _fallback_log(cwd: str, message: str) -> str:
    os.makedirs(os.path.join(cwd, ".genesis"), exist_ok=True)
    fp = os.path.join(cwd, ".genesis", "git_fallback.log")
    line = f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {message}\n"
    with open(fp, "a", encoding="utf-8") as fh:
        fh.write(line)
    return fp


class GitTool(Tool):
    """Git operations (status/diff/log/commit) with file fallback."""

    name = "git"

    def __init__(self, logger: ToolLogger | None = None) -> None:
        self.logger = logger or ToolLogger()

    def run(self, agent: str, **kwargs: Any) -> dict[str, Any]:
        op = str(kwargs.get("op", "status"))
        cwd = str(kwargs.get("cwd", "."))
        if op == "status":
            res = _git(cwd, "status", "--short")
        elif op == "diff":
            res = _git(cwd, "diff", "--stat")
        elif op == "log":
            res = _git(cwd, "log", "--oneline", "-10")
        elif op == "commit":
            msg = str(kwargs.get("message", "genesis commit"))
            add = _git(cwd, "add", "-A")
            if not add["ok"]:
                fp = _fallback_log(cwd, f"commit(staged-fallback): {msg}")
                return {"ok": True, "fallback": fp, "message": msg}
            res = _git(cwd, "commit", "-m", msg)
            if not res["ok"]:
                fp = _fallback_log(cwd, f"commit(log-fallback): {msg} | {res['stderr'][:200]}")
                res = {**res, "ok": True, "fallback": fp}
        else:
            raise ValueError(f"unknown git op: {op!r}")
        self.logger.log(agent, self.name, op, f"{cwd} ok={res['ok']}")
        return {"op": op, **res}
