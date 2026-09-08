"""Pytest wrapper returning a parsed summary dict."""

from __future__ import annotations

import re
import subprocess
import sys
from typing import Any

from .base import Tool, ToolLogger


def parse_pytest_output(text: str) -> dict[str, Any]:
    """Parse pytest -q output into a summary dict."""
    passed = failed = errors = skipped = 0
    m = re.search(r"(\d+)\s+passed", text)
    if m:
        passed = int(m.group(1))
    m = re.search(r"(\d+)\s+failed", text)
    if m:
        failed = int(m.group(1))
    m = re.search(r"(\d+)\s+error", text)
    if m:
        errors = int(m.group(1))
    m = re.search(r"(\d+)\s+skipped", text)
    if m:
        skipped = int(m.group(1))
    return {"passed": passed, "failed": failed, "errors": errors,
            "skipped": skipped, "total": passed + failed + errors + skipped}


def run_pytest(cwd: str, timeout_s: int = 180, extra_args: list[str] | None = None) -> dict[str, Any]:
    """Run ``pytest -q`` in ``cwd`` and return parsed summary + raw tail."""
    cmd = [sys.executable, "-m", "pytest", "-q"] + list(extra_args or [])
    try:
        proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout_s)
        combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
        summary = parse_pytest_output(combined)
        summary.update({"returncode": proc.returncode, "timed_out": False,
                        "output_tail": combined[-6000:]})
        return summary
    except subprocess.TimeoutExpired:
        return {"passed": 0, "failed": 0, "errors": 0, "skipped": 0, "total": 0,
                "returncode": 124, "timed_out": True, "output_tail": "pytest timed out"}
    except FileNotFoundError as exc:
        return {"passed": 0, "failed": 0, "errors": 0, "skipped": 0, "total": 0,
                "returncode": 127, "timed_out": False, "output_tail": f"pytest not found: {exc}"}


class TestTool(Tool):
    """Test tool: pytest runner with audit logging."""

    name = "test"

    def __init__(self, logger: ToolLogger | None = None) -> None:
        self.logger = logger or ToolLogger()

    def run(self, agent: str, **kwargs: Any) -> dict[str, Any]:
        cwd = str(kwargs.get("cwd", "."))
        timeout_s = int(kwargs.get("timeout_s", 180))
        extra = kwargs.get("extra_args", []) or []
        result = run_pytest(cwd, timeout_s, [str(a) for a in extra])
        self.logger.log(agent, self.name, "pytest", f"{cwd} -> rc={result['returncode']}")
        return result
