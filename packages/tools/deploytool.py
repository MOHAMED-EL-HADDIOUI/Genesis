"""Deploy tool: stage artifacts + write a deployment manifest."""

from __future__ import annotations

import json
import os
import shutil
import time
from typing import Any

from .base import Tool, ToolLogger


def stage_deployment(src_dir: str, dest_dir: str, *, version: str = "0.1.0",
                     environment: str = "staging") -> dict[str, Any]:
    """Copy ``src_dir`` tree to ``dest_dir`` and write deploy_manifest.json."""
    os.makedirs(dest_dir, exist_ok=True)
    dest_abs = os.path.abspath(dest_dir)
    src_abs = os.path.abspath(src_dir)
    dest_rel = os.path.relpath(dest_abs, src_abs) if dest_abs.startswith(src_abs) else ""
    skip_top = dest_rel.split(os.sep)[0] if dest_rel not in ("", ".") else ""
    copied = 0
    for dirpath, dirnames, filenames in os.walk(src_dir):
        # Skip noise dirs and the destination subtree itself.
        dirnames[:] = [d for d in dirnames
                       if d not in {".git", "__pycache__", ".pytest_cache", "node_modules", ".venv", "venv"}
                       and not (os.path.relpath(os.path.join(dirpath, d), src_abs) == dest_rel
                                or (skip_top and os.path.relpath(os.path.join(dirpath, d), src_abs).split(os.sep)[0] == skip_top))]
        rel = os.path.relpath(dirpath, src_dir)
        for fn in filenames:
            if fn == "deploy_manifest.json":
                continue
            src = os.path.join(dirpath, fn)
            dst = os.path.join(dest_dir, rel if rel != "." else "", fn)
            os.makedirs(os.path.dirname(dst) or dest_dir, exist_ok=True)
            shutil.copy2(src, dst)
            copied += 1
    manifest = {
        "version": version,
        "environment": environment,
        "files_staged": copied,
        "deployed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source": os.path.abspath(src_dir),
    }
    with open(os.path.join(dest_dir, "deploy_manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)
    return {"ok": True, "dest": os.path.abspath(dest_dir), "manifest": manifest}


class DeployTool(Tool):
    """Deployment staging tool with audit logging."""

    name = "deploy"

    def __init__(self, logger: ToolLogger | None = None) -> None:
        self.logger = logger or ToolLogger()

    def run(self, agent: str, **kwargs: Any) -> dict[str, Any]:
        src = str(kwargs.get("src", "."))
        dest = str(kwargs.get("dest", "deploys/latest"))
        result = stage_deployment(src, dest, version=str(kwargs.get("version", "0.1.0")),
                                  environment=str(kwargs.get("environment", "staging")))
        self.logger.log(agent, self.name, "stage", f"{src} -> {dest}")
        return result
