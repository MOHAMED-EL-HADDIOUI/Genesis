"""KubernetesRuntime: Job manifests + kubectl lifecycle (SKIPPED w/o cluster)."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from .base import RunResult, RunSpec, UnavailableError
from .netpolicy import NetworkPolicy


def build_job_manifest(spec: RunSpec, job_name: str, namespace: str = "default") -> dict[str, Any]:
    mem_mb = int(spec.limits.get("memory_mb") or 512)
    cpu = str(spec.limits.get("cpus") or "1")
    deadline = int(spec.limits.get("timeout_s") or 300)
    return {
        "apiVersion": "batch/v1", "kind": "Job",
        "metadata": {"name": job_name, "namespace": namespace,
                     "labels": {"genesis-run": job_name}},
        "spec": {"ttlSecondsAfterFinished": 300, "activeDeadlineSeconds": deadline,
                 "template": {"spec": {"restartPolicy": "Never",
                    "securityContext": {"runAsNonRoot": True, "runAsUser": 65534},
                    "containers": [{
                        "name": "work",
                        "image": spec.image or "python:3.12-slim",
                        "command": list(spec.cmd) or ["python", "-c", "print('ok')"],
                        "resources": {
                            "requests": {"cpu": cpu, "memory": f"{mem_mb}Mi"},
                            "limits": {"cpu": cpu, "memory": f"{mem_mb}Mi"}},
                        "securityContext": {"allowPrivilegeEscalation": False,
                                            "runAsNonRoot": True,
                                            "readOnlyRootFilesystem": True}}]}}}}


def network_policy_stub(job_name: str, namespace: str = "default") -> dict[str, Any]:
    return {"apiVersion": "networking.k8s.io/v1", "kind": "NetworkPolicy",
            "metadata": {"name": f"{job_name}-deny", "namespace": namespace},
            "spec": {"podSelector": {"matchLabels": {"genesis-run": job_name}},
                     "policyTypes": ["Ingress", "Egress"]}}


class KubernetesRuntime:
    name = "k8s"

    def probe(self) -> dict[str, object]:
        if not shutil.which("kubectl"):
            return {"ok": False, "skipped": True, "reason": "kubectl not found"}
        try:
            r = subprocess.run(["kubectl", "cluster-info", "--request-timeout=8s"],
                               capture_output=True, text=True, timeout=20)
            if r.returncode != 0:
                return {"ok": False, "skipped": True, "reason": "no cluster reachable"}
            return {"ok": True, "runtime": "k8s"}
        except Exception:
            return {"ok": False, "skipped": True, "reason": "probe failed"}

    def preflight(self) -> dict[str, object]:
        return self.probe()

    def run(self, spec: RunSpec) -> RunResult:
        NetworkPolicy.validate(spec)
        pre = self.probe()
        if not pre.get("ok"):
            raise UnavailableError(str(pre.get("reason")))
        import json as _j
        import uuid as _u
        job = f"genesis-{_u.uuid4().hex[:10]}"
        with tempfile.TemporaryDirectory(prefix="genesis-k8s-") as td:
            mf = Path(td) / "job.yaml"
            mf.write_text(_j.dumps(build_job_manifest(spec, job)), encoding="utf-8")
            try:
                subprocess.run(["kubectl", "apply", "-f", str(mf)], capture_output=True,
                               text=True, timeout=60, check=True)
                w = subprocess.run(["kubectl", "wait", f"job/{job}", "--for=condition=complete",
                                    "--timeout=300s"], capture_output=True, text=True, timeout=330)
                logs = subprocess.run(["kubectl", "logs", f"job/{job}"], capture_output=True,
                                      text=True, timeout=60)
            finally:
                subprocess.run(["kubectl", "delete", "job", job, "--ignore-not-found"],
                               capture_output=True, timeout=60)
        if w.returncode != 0:
            return RunResult(exit_code=1, stderr=(w.stderr or "job failed")[:2000],
                             usage={"runtime": "k8s"}, runtime=self.name)
        return RunResult(exit_code=0, stdout=(logs.stdout or "")[:262144],
                         usage={"runtime": "k8s"}, runtime=self.name)
