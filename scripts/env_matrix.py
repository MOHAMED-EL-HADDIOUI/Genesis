#!/usr/bin/env python3
"""Genesis env matrix (v0.4, C7): LOCAL/CI/DOCKER/CLOUD rows as PASS/SKIPPED.

Stdlib only. Never prints credential values — only presence signals.
Standalone (``python scripts/env_matrix.py``); ``genesis verify-all`` embeds
the same rows via ``env_matrix_rows()`` in ``apps/cli/genesis.py``.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path


def _docker_state() -> tuple[str, str]:
    exe = shutil.which("docker")
    if not exe:
        return "SKIPPED", "docker CLI not found (LOCAL runtime)"
    try:
        p = subprocess.run([exe, "info", "--format", "{{.ServerVersion}}"],
                           capture_output=True, text=True, timeout=4)
    except (OSError, subprocess.SubprocessError) as exc:
        return "SKIPPED", f"docker probe failed: {exc}"
    if p.returncode == 0 and p.stdout.strip():
        img = ""
        try:
            q = subprocess.run(
                [exe, "images", "--format", "{{.Repository}}:{{.Tag}}"],
                capture_output=True, text=True, timeout=10)
            if q.returncode == 0:
                have = [l for l in q.stdout.splitlines()
                        if "genesis" in l.lower()]
                img = f"; genesis images: {len(have)}" if have else "; no genesis images"
        except (OSError, subprocess.SubprocessError):
            pass
        return "PASS", f"daemon up (server {p.stdout.strip()}){img}"
    return "SKIPPED", "CLI present, daemon unreachable (LOCAL runtime)"


def _kubectl_state() -> tuple[bool, str]:
    exe = shutil.which("kubectl")
    if not exe:
        return False, "no kubectl"
    try:
        p = subprocess.run([exe, "version", "--client=true"],
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return False, "kubectl probe failed"
    return (p.returncode == 0,
            "kubectl client ok" if p.returncode == 0 else "kubectl client error")


def matrix() -> list[dict]:
    """Compute the four env rows. Pure stdlib; safe to call from CLI/tests."""
    rows: list[dict] = [
        {"env": "LOCAL", "verdict": "PASS",
         "evidence": f"python {sys.version.split()[0]} stdlib surface"},
    ]
    ci = bool(os.environ.get("CI") or os.environ.get("GITHUB_ACTIONS"))
    rows.append({"env": "CI", "verdict": "PASS" if ci else "SKIPPED",
                 "evidence": "CI=true detected" if ci else "CI env vars absent"})
    d_verdict, d_ev = _docker_state()
    rows.append({"env": "DOCKER", "verdict": d_verdict, "evidence": d_ev})
    creds = [k for k in ("AWS_ACCESS_KEY_ID", "AZURE_SUBSCRIPTION_ID",
                         "GOOGLE_APPLICATION_CREDENTIALS", "KUBECONFIG")
             if os.environ.get(k)]
    has_kubectl, k_ev = _kubectl_state()
    if creds or has_kubectl:
        rows.append({"env": "CLOUD", "verdict": "WARN",
                     "evidence": f"{len(creds)} cred vars; {k_ev} — plan-only, apply SKIP-contract"})
    else:
        rows.append({"env": "CLOUD", "verdict": "SKIPPED",
                     "evidence": "no provider creds, no kubectl (plan-only offline)"})
    return rows


def main() -> int:
    rows = matrix()
    print("| env | verdict | evidence |")
    print("|---|---|---|")
    for r in rows:
        print(f"| {r['env']} | {r['verdict']} | {r['evidence']} |")
    root = Path(__file__).resolve().parents[1]
    _ = root  # repo root anchor (docs/CLOUD.md has the provider runbooks)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
