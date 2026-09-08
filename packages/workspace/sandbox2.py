"""Temp-isolated subprocess execution for project workspaces (stdlib only).

Windows limits (documented, not hidden): this sandbox provides
*process-level* isolation only — sanitized environment, working-directory
jailing, output caps, and process-group kill on timeout. It does **not**
provide true network, CPU, or memory isolation on Windows (no Job Objects /
containers here); do not run untrusted native binaries expecting a hard
security boundary. Treat it as build/test isolation for generated projects.
"""

from __future__ import annotations

import os
import shlex
import signal
import subprocess
from pathlib import Path
from typing import Any

_STRIP_PREFIXES = ("SECRET", "TOKEN", "AWS_", "OPENAI_", "ANTHROPIC_", "GOOGLE_", "GH_", "GITHUB_")
_STRIP_EXACT = {"API_KEY", "SECRET_KEY", "PASSWORD", "DATABASE_URL"}


def sanitized_env() -> dict[str, str]:
    """Copy of the process env minus credential-shaped variables."""
    env: dict[str, str] = {}
    for k, v in os.environ.items():
        ku = k.upper()
        if ku in _STRIP_EXACT or ku.startswith(_STRIP_PREFIXES):
            continue
        env[k] = v
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def _truncate(text: str, max_bytes: int) -> tuple[str, bool]:
    raw = text.encode("utf-8", "replace")
    if len(raw) <= max_bytes:
        return text, False
    cut = raw[-max_bytes:].decode("utf-8", "replace")
    return f"...[truncated {len(raw) - max_bytes} bytes]...\n" + cut, True


def _kill_tree(proc: "subprocess.Popen[str]") -> None:
    """Kill a process group: POSIX killpg, Windows taskkill /T fallback."""
    try:
        if os.name == "nt":
            try:
                subprocess.run(
                    ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                    capture_output=True, timeout=10,
                )
            except Exception:
                pass
        else:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except Exception:
                pass
    finally:
        try:
            proc.kill()
        except Exception:
            pass


def run(
    cmd: list[str] | str,
    cwd: str = ".",
    timeout_s: int = 30,
    max_output_kb: int = 256,
    jail: str | None = None,
) -> dict[str, Any]:
    """Run ``cmd`` in ``cwd`` with a timeout and output caps.

    Returns ``{returncode, stdout, stderr, timed_out, truncated}``.
    ``jail`` optionally confines ``cwd`` (resolved ``cwd`` must live under
    resolved ``jail``). Timeouts kill the whole process group and report
    ``returncode`` 124 with ``timed_out=True``.
    """
    argv = shlex.split(cmd) if isinstance(cmd, str) else [str(c) for c in cmd]
    if not argv:
        raise ValueError("empty command")
    target = Path(cwd).resolve()
    if not target.is_dir():
        return {"returncode": 127, "stdout": "", "stderr": f"cwd not found: {cwd}",
                "timed_out": False, "truncated": False}
    if jail is not None:
        base = Path(jail).resolve()
        try:
            target.relative_to(base)
        except ValueError:
            return {"returncode": 1, "stdout": "", "stderr": f"cwd escapes jail: {cwd}",
                    "timed_out": False, "truncated": False}
    try:
        timeout_s = max(1, int(timeout_s))
    except (TypeError, ValueError):
        timeout_s = 30
    max_bytes = max(8, int(max_output_kb)) * 1024

    popen_kwargs: dict[str, Any] = {
        "cwd": str(target), "env": sanitized_env(),
        "stdout": subprocess.PIPE, "stderr": subprocess.PIPE,
        "text": True, "errors": "replace",
    }
    if os.name == "nt":
        flag = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        if flag:
            popen_kwargs["creationflags"] = flag
    else:
        popen_kwargs["start_new_session"] = True

    try:
        proc = subprocess.Popen(argv, **popen_kwargs)
    except FileNotFoundError as exc:
        return {"returncode": 127, "stdout": "", "stderr": str(exc),
                "timed_out": False, "truncated": False}
    except OSError as exc:
        return {"returncode": 1, "stdout": "", "stderr": str(exc),
                "timed_out": False, "truncated": False}
    try:
        out, err = proc.communicate(timeout=timeout_s)
        timed_out = False
        code = proc.returncode
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        try:
            out, err = proc.communicate(timeout=10)
        except Exception:
            out, err = "", ""
        timed_out = True
        code = 124
        err = (err or "") + f"\n[timeout after {timeout_s}s; process group killed]"
    out_s, t1 = _truncate(out or "", max_bytes)
    err_s, t2 = _truncate(err or "", max_bytes)
    return {"returncode": int(code), "stdout": out_s, "stderr": err_s,
            "timed_out": bool(timed_out), "truncated": bool(t1 or t2)}
