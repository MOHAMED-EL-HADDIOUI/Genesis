"""Allowlisted shell execution with timeout."""

from __future__ import annotations

import os
import shlex
import subprocess
from pathlib import Path
from typing import Any

from .base import Tool, ToolLogger

DEFAULT_ALLOWLIST = ("npm", "pytest", "python", "node")


class ShellTool(Tool):
    """Run shell commands whose argv[0] is allowlisted."""

    name = "shell"

    def __init__(
        self,
        allowlist: tuple[str, ...] = DEFAULT_ALLOWLIST,
        default_timeout_s: int = 120,
        logger: ToolLogger | None = None,
    ) -> None:
        self.allowlist = tuple(allowlist)
        self.default_timeout_s = default_timeout_s
        self.logger = logger or ToolLogger()

    def _check(self, cmd: list[str]) -> None:
        if not cmd:
            raise ValueError("empty command")
        base = os.path.basename(cmd[0]).lower()
        stem = base[:-4] if base.endswith(".exe") else base
        allowed = {a.lower() for a in self.allowlist}
        if stem not in allowed and base not in allowed:
            raise ValueError(f"command not allowlisted: {cmd[0]!r} (allowed: {sorted(allowed)})")

    def run(self, agent: str, **kwargs: Any) -> dict[str, Any]:
        cmd = kwargs.get("cmd", [])
        if isinstance(cmd, str):
            cmd = shlex.split(cmd)
        cmd = [str(c) for c in cmd]
        cwd = str(kwargs.get("cwd", "."))
        timeout_s = int(kwargs.get("timeout_s", self.default_timeout_s))
        return self.exec(agent, cmd, cwd=cwd, timeout_s=timeout_s)

    def exec(self, agent: str, cmd: list[str], cwd: str = ".", timeout_s: int = 120) -> dict[str, Any]:
        """Execute an allowlisted command; returns returncode/stdout/stderr."""
        self._check(cmd)
        Path(cwd).mkdir(parents=True, exist_ok=True)
        try:
            proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout_s)
            result = {"returncode": proc.returncode, "stdout": proc.stdout[-8000:],
                      "stderr": proc.stderr[-8000:], "timed_out": False, "cmd": cmd}
        except subprocess.TimeoutExpired as exc:
            result = {"returncode": 124, "stdout": str(exc.stdout or "")[-8000:],
                      "stderr": "timeout", "timed_out": True, "cmd": cmd}
        self.logger.log(agent, self.name, "exec", f"{' '.join(cmd)} -> {result['returncode']}")
        return result
