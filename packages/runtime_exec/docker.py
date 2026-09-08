"""DockerRuntime: real container isolation via the Docker CLI (no SDK).

Per run: non-root user, read-only base fs, ephemeral rw /work, network none
(default), CPU/memory/PID quotas, labels genesis-run=*, rm -f cleanup.
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

from .base import RunResult, RunSpec, UnavailableError
from .netpolicy import NetworkPolicy

LABEL = "genesis-run"


def _exe() -> str:
    exe = shutil.which("docker")
    if not exe:
        raise UnavailableError("docker CLI not found")
    return exe


def docker_available() -> bool:
    try:
        r = subprocess.run([_exe(), "info", "--format", "{{.ServerVersion}}"],
                           capture_output=True, text=True, timeout=15)
        return r.returncode == 0
    except Exception:
        return False


def list_genesis_containers() -> list[str]:
    try:
        r = subprocess.run([_exe(), "ps", "-aq", "--filter", f"label={LABEL}"],
                           capture_output=True, text=True, timeout=30)
        return [x for x in r.stdout.split() if x.strip()]
    except Exception:
        return []


class DockerRuntime:
    name = "docker"

    def __init__(self, image: str = "python:3.12-slim") -> None:
        self.image = image

    def probe(self) -> dict[str, object]:
        try:
            r = subprocess.run([_exe(), "info", "--format", "{{.ServerVersion}}"],
                               capture_output=True, text=True, timeout=15)
            if r.returncode != 0:
                return {"ok": False, "reason": (r.stderr or "daemon unreachable")[:300]}
            return {"ok": True, "version": r.stdout.strip(), "runtime": "docker"}
        except Exception as exc:
            return {"ok": False, "reason": f"{type(exc).__name__}: {exc}"[:300]}

    def preflight(self) -> dict[str, object]:
        return self.probe()

    def run(self, spec: RunSpec) -> RunResult:
        NetworkPolicy.validate(spec)
        if not docker_available():
            raise UnavailableError("docker daemon unreachable")
        image = spec.image or self.image
        timeout = int(spec.limits.get("timeout_s") or 180)
        mem_mb = int(spec.limits.get("memory_mb") or 512)
        cpus = str(spec.limits.get("cpus") or "1.0")
        pids = str(spec.limits.get("pids") or 128)
        max_kb = int(spec.limits.get("max_output_kb") or 256)
        run_id = uuid.uuid4().hex[:12]
        cname = f"genesis-{run_id}"
        t0 = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="genesis-dock-") as td:
            work = Path(td) / "work"
            work.mkdir()
            for rel, content in spec.all_files().items():
                p = (work / rel).resolve()
                if work not in p.parents and p != work:
                    return RunResult(exit_code=1, stderr=f"path escapes workspace: {rel}",
                                     usage={"runtime": "docker"}, runtime=self.name)
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content, encoding="utf-8")
            args = ["run", "--rm", "--name", cname, "-u", "nobody",
                    "--read-only", "-v", f"{work}:/work:rw", "-w", "/work",
                    "--cpus", cpus, "--memory", f"{mem_mb}m", "--pids-limit", pids,
                    "--stop-timeout", "10", "--label", f"{LABEL}={run_id}",
                    "--network", "none"]
            for k, v in {**spec.env, **spec.secrets}.items():
                args += ["-e", f"{k}={v}"]
            args += [image, *(spec.cmd or ["python", "-c", "print('ok')"])]
            try:
                proc = subprocess.run([_exe(), *args], capture_output=True, text=True,
                                      timeout=timeout + 60)
                timed_out = False
            except subprocess.TimeoutExpired:
                try:
                    subprocess.run([_exe(), "rm", "-f", cname], capture_output=True, timeout=30)
                except Exception:
                    pass
                return RunResult(exit_code=124, stderr="timeout", timed_out=True,
                                 usage={"runtime": "docker"}, runtime=self.name)
        dt = round((time.monotonic() - t0) * 1000)
        out, err, trunc = proc.stdout or "", proc.stderr or "", False
        if len(out.encode("utf-8")) > max_kb * 1024:
            out = out.encode("utf-8")[: max_kb * 1024].decode("utf-8", "ignore")
            trunc = True
        return RunResult(exit_code=proc.returncode, stdout=out, stderr=err,
                         timed_out=timed_out, truncated=trunc,
                         usage={"runtime": "docker", "truncated": trunc, "wall_ms": dt,
                                "memory_limit_mb": mem_mb, "network": "disabled"},
                         runtime=self.name)
