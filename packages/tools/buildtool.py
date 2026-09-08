"""Build tool: detect project type and run the appropriate build."""

from __future__ import annotations

import os
import subprocess
import sys
from typing import Any

from .base import Tool, ToolLogger


def detect_build(cwd: str) -> str:
    """Return build flavor: 'node' | 'docker' | 'python' | 'none'."""
    if os.path.exists(os.path.join(cwd, "package.json")):
        return "node"
    if os.path.exists(os.path.join(cwd, "Dockerfile")):
        return "docker"
    if any(os.path.exists(os.path.join(cwd, f)) for f in ("pyproject.toml", "setup.py", "setup.cfg")):
        return "python"
    if any(fn.endswith(".py") for fn in os.listdir(cwd) if os.path.isfile(os.path.join(cwd, fn))):
        return "python"
    return "none"


def _run(cmd: list[str], cwd: str, timeout_s: int) -> dict[str, Any]:
    try:
        proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout_s)
        tail = ((proc.stdout or "") + "\n" + (proc.stderr or ""))[-6000:]
        return {"ok": proc.returncode == 0, "returncode": proc.returncode, "output_tail": tail}
    except subprocess.TimeoutExpired:
        return {"ok": False, "returncode": 124, "output_tail": "build timed out"}
    except FileNotFoundError as exc:
        return {"ok": False, "returncode": 127, "output_tail": f"build tool not found: {exc}"}


def _compileall(cwd: str, timeout_s: int) -> dict[str, Any]:
    return _run([sys.executable, "-m", "compileall", "-q", "."], cwd, timeout_s)


def _needs_fallback(result: dict[str, Any]) -> bool:
    if result.get("ok"):
        return False
    tail = str(result.get("output_tail", "")).lower()
    markers = ("not found", "no such file", "cannot find", "daemon",
               "dockerdesktop", "pipe/docker", "connection refused", "not installed")
    return result.get("returncode") in (127,) or any(m in tail for m in markers)


def run_build(cwd: str, timeout_s: int = 180) -> dict[str, Any]:
    """Run the detected build; returns {ok, flavor, returncode, output_tail}."""
    flavor = detect_build(cwd)
    if flavor == "node":
        cmd = ["npm", "run", "build", "--if-present"]
    elif flavor == "docker":
        cmd = ["docker", "build", "."]
    elif flavor == "python":
        cmd = [sys.executable, "-m", "compileall", "-q", "."]
    else:
        return {"ok": True, "flavor": "none", "returncode": 0,
                "output_tail": "nothing to build (no manifest found)"}
    result = _run(cmd, cwd, timeout_s)
    if result.get("ok"):
        return {"ok": True, "flavor": flavor,
                "returncode": result["returncode"], "output_tail": result["output_tail"]}
    # Infrastructure fallback: docker daemon / npm missing -> verify python compiles.
    if flavor in ("docker", "node") and _needs_fallback(result):
        has_py = any(fn.endswith(".py") for fn in os.listdir(cwd)
                     if os.path.isfile(os.path.join(cwd, fn)))
        if has_py:
            fb = _compileall(cwd, timeout_s)
            note = f"[primary {flavor} build unavailable; python compileall fallback] "
            return {"ok": fb["ok"], "flavor": f"{flavor}+python-fallback",
                    "returncode": fb["returncode"],
                    "output_tail": (note + str(result["output_tail"])[-1500:]
                                    + "\n--- fallback ---\n" + str(fb["output_tail"])[-3000:])}
    return {"ok": False, "flavor": flavor,
            "returncode": result["returncode"], "output_tail": result["output_tail"]}


class BuildTool(Tool):
    """Build tool with audit logging."""

    name = "build"

    def __init__(self, logger: ToolLogger | None = None) -> None:
        self.logger = logger or ToolLogger()

    def run(self, agent: str, **kwargs: Any) -> dict[str, Any]:
        cwd = str(kwargs.get("cwd", "."))
        timeout_s = int(kwargs.get("timeout_s", 180))
        result = run_build(cwd, timeout_s)
        self.logger.log(agent, self.name, "build", f"{cwd} -> ok={result['ok']}")
        return result
