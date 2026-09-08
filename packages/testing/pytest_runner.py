"""Pytest runner used by the testing package and the pipeline."""

from __future__ import annotations

import subprocess
import sys
from typing import Any

from packages.tools.testtool import parse_pytest_output


def run_pytest_json(cwd: str, timeout_s: int = 180) -> dict[str, Any]:
    """Run pytest quietly in ``cwd``; return parsed summary + pass flag."""
    cmd = [sys.executable, "-m", "pytest", "-q"]
    try:
        proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout_s)
        combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
        summary = parse_pytest_output(combined)
        summary.update({"returncode": proc.returncode,
                        "passed_all": proc.returncode == 0,
                        "timed_out": False, "output_tail": combined[-6000:]})
        return summary
    except subprocess.TimeoutExpired:
        return {"passed": 0, "failed": 0, "errors": 0, "skipped": 0, "total": 0,
                "returncode": 124, "passed_all": False, "timed_out": True,
                "output_tail": "pytest timed out"}
    except FileNotFoundError as exc:
        return {"passed": 0, "failed": 0, "errors": 0, "skipped": 0, "total": 0,
                "returncode": 127, "passed_all": False, "timed_out": False,
                "output_tail": f"pytest not found: {exc}"}
