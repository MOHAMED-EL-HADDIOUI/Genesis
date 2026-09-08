"""LocalRuntime: hardened subprocess jail (stdlib only).

Enforced: workspace jail, sanitized env, output caps, timeout + group kill.
Windows limits (documented): no user namespacing, no CPU/memory/PID quotas,
no network isolation — use DockerRuntime for those.
"""
from __future__ import annotations

import os
import subprocess
import tempfile
import time
from pathlib import Path

from .base import RunResult, RunSpec
from .netpolicy import NetworkPolicy


def _sanitized_env(extra: dict[str, str]) -> dict[str, str]:
    """Blocklist strip: full env minus secret-looking keys.

    An allowlist broke Winsock/subprocess on Windows (WinError 10106), so we
    copy the parent env and remove likely-secret keys instead. Values from
    spec.secrets are added back explicitly by the caller (broker-authorized).
    """
    import re as _re
    drop = _re.compile(r"(SECRET|TOKEN|KEY|PASSWORD|PASSWD|CREDENTIAL|PRIVATE|AWS_|AZURE_|GCP_|GITHUB_|OPENAI_|ANTHROPIC_)", _re.I)
    env = {k: v for k, v in os.environ.items() if not drop.search(k)}
    env.update(extra)
    return env


class LocalRuntime:
    name = "local"

    def __init__(self, max_output_kb: int = 256) -> None:
        self.max_output_kb = max_output_kb

    def probe(self) -> dict[str, object]:
        return {"ok": True, "runtime": "local"}

    def preflight(self) -> dict[str, object]:
        return {"ok": True, "runtime": "local"}

    def run(self, spec: RunSpec) -> RunResult:
        NetworkPolicy.validate(spec)
        timeout = int(spec.limits.get("timeout_s") or 120)
        max_kb = int(spec.limits.get("max_output_kb") or self.max_output_kb)
        t0 = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="genesis-local-") as td:
            root = Path(td)
            for rel, content in spec.all_files().items():
                p = (root / rel).resolve()
                if root not in p.parents and p != root:
                    return RunResult(exit_code=1, stderr=f"path escapes workspace: {rel}",
                                     usage={"runtime": "local"}, runtime=self.name)
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content, encoding="utf-8")
            cmd = list(spec.cmd) or ["python", "-c", "print('ok')"]
            env = _sanitized_env({**spec.env, **spec.secrets})
            try:
                proc = subprocess.Popen(cmd, cwd=str(root), env=env,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                        creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
                try:
                    out, err = proc.communicate(timeout=timeout)
                    timed_out = False
                except subprocess.TimeoutExpired:
                    try:
                        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                                       capture_output=True, timeout=10)
                    except Exception:
                        proc.kill()
                    out, err = proc.communicate()
                    return RunResult(exit_code=124, stdout=out or "", stderr=err or "",
                                     timed_out=True, usage={"runtime": "local"}, runtime=self.name)
            except FileNotFoundError as exc:
                return RunResult(exit_code=127, stderr=str(exc)[:1000],
                                 usage={"runtime": "local"}, runtime=self.name)
        dt = round((time.monotonic() - t0) * 1000)
        trunc = False
        if len(out.encode("utf-8")) > max_kb * 1024:
            raw = out.encode("utf-8")[: max_kb * 1024]
            out = raw.decode("utf-8", "ignore")
            trunc = True
        if len(err.encode("utf-8")) > max_kb * 1024:
            err = err.encode("utf-8")[: max_kb * 1024].decode("utf-8", "ignore")
            trunc = True
        return RunResult(exit_code=proc.returncode, stdout=out, stderr=err,
                         timed_out=timed_out, truncated=trunc,
                         usage={"runtime": "local", "truncated": trunc, "wall_ms": dt},
                         runtime=self.name)
