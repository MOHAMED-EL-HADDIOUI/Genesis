"""Sandboxed subprocess execution.

Copies ``cwd`` into a temp dir, strips risky env vars, runs the command
with a timeout, then cleans up. Not a security boundary against native
code — it provides isolation for build/test of generated projects.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from typing import Any

_STRIP_PREFIXES = ("SECRET", "TOKEN", "AWS_", "OPENAI_", "ANTHROPIC_", "GOOGLE_", "GH_", "GITHUB_")
_STRIP_EXACT = {"API_KEY", "SECRET_KEY", "PASSWORD", "DATABASE_URL"}


def _sanitized_env() -> dict[str, str]:
    env: dict[str, str] = {}
    for k, v in os.environ.items():
        ku = k.upper()
        if ku in _STRIP_EXACT or ku.startswith(_STRIP_PREFIXES):
            continue
        env[k] = v
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def run_in_sandbox(
    cmd: list[str] | str,
    cwd: str = ".",
    timeout_s: int = 120,
    mem_mb: int = 512,
) -> dict[str, Any]:
    """Run ``cmd`` against a temp copy of ``cwd``.

    Returns ``{returncode, stdout, stderr, timed_out}``. ``mem_mb`` is
    recorded but enforcement is platform-specific (best effort).
    """
    import shlex as _shlex

    argv = _shlex.split(cmd) if isinstance(cmd, str) else [str(c) for c in cmd]
    if not argv:
        raise ValueError("empty command")
    tmp = tempfile.mkdtemp(prefix="genesis_sbx_")
    try:
        src = os.path.abspath(cwd)
        if os.path.isdir(src):
            for entry in os.listdir(src):
                if entry in {".git", "__pycache__", ".pytest_cache", "node_modules", ".venv", "venv"}:
                    continue
                s = os.path.join(src, entry)
                d = os.path.join(tmp, entry)
                try:
                    if os.path.isdir(s) and not os.path.islink(s):
                        shutil.copytree(s, d, ignore=shutil.ignore_patterns(
                            "__pycache__", ".pytest_cache", "*.pyc"))
                    else:
                        shutil.copy2(s, d)
                except OSError:
                    continue
        try:
            proc = subprocess.run(argv, cwd=tmp, capture_output=True, text=True,
                                  timeout=timeout_s, env=_sanitized_env())
            return {"returncode": proc.returncode, "stdout": (proc.stdout or "")[-12000:],
                    "stderr": (proc.stderr or "")[-12000:], "timed_out": False,
                    "mem_mb": int(mem_mb)}
        except subprocess.TimeoutExpired as exc:
            out = (exc.stdout or b"") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            err = (exc.stderr or b"") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
            if isinstance(out, bytes):
                out = out.decode("utf-8", "replace")
            if isinstance(err, bytes):
                err = err.decode("utf-8", "replace")
            return {"returncode": 124, "stdout": str(out)[-12000:],
                    "stderr": (str(err)[-12000:] or "timeout"), "timed_out": True,
                    "mem_mb": int(mem_mb)}
        except FileNotFoundError as exc:
            return {"returncode": 127, "stdout": "", "stderr": str(exc),
                    "timed_out": False, "mem_mb": int(mem_mb)}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
