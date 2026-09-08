"""Runtime contracts: spec, network, result, errors, accounting (stdlib only)."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any


class PolicyDeniedError(Exception):
    def __init__(self, message: str, code: str = "net_policy") -> None:
        super().__init__(message)
        self.code = code


class UnavailableError(Exception):
    pass


@dataclass
class Network:
    mode: str = "disabled"
    hosts: list[str] = field(default_factory=list)
    approved: bool = False

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "Network":
        data = data or {}
        return cls(mode=str(data.get("mode") or "disabled").lower(),
                   hosts=[str(h) for h in (data.get("hosts") or [])],
                   approved=bool(data.get("approved")))


@dataclass
class RunSpec:
    image: str = ""
    cmd: list[str] = field(default_factory=list)
    work_files: dict[str, str] = field(default_factory=dict)
    files: dict[str, str] = field(default_factory=dict)
    limits: dict[str, Any] = field(default_factory=dict)
    network: Network = field(default_factory=Network)
    env: dict[str, str] = field(default_factory=dict)
    secrets: dict[str, str] = field(default_factory=dict)
    labels: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RunSpec":
        net = data.get("network")
        network = net if isinstance(net, Network) else Network.from_dict(net if isinstance(net, dict) else None)
        files = dict(data.get("files") or {})
        work = dict(data.get("work_files") or files)
        return cls(image=str(data.get("image") or ""),
                   cmd=[str(c) for c in (data.get("cmd") or [])],
                   work_files=work, files=files,
                   limits=dict(data.get("limits") or {}),
                   network=network,
                   env={str(k): str(v) for k, v in (data.get("env") or {}).items()},
                   secrets={str(k): str(v) for k, v in (data.get("secrets") or {}).items()},
                   labels={str(k): str(v) for k, v in (data.get("labels") or {}).items()})

    def all_files(self) -> dict[str, str]:
        merged = dict(self.files)
        merged.update(self.work_files)
        return merged


@dataclass
class RunResult:
    exit_code: int
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False
    truncated: bool = False
    usage: dict[str, Any] = field(default_factory=dict)
    runtime: str = ""


def record_runtime_run(conn: Any, org_id: str, project_id: str, runtime: str,
                       spec: RunSpec, res: RunResult, status: str) -> str:
    """Persist execution accounting (creates table on throwaway handles)."""
    import uuid as _u
    from datetime import datetime, timezone
    conn.execute(
        "CREATE TABLE IF NOT EXISTS runtime_runs (id TEXT PRIMARY KEY, org_id TEXT NOT NULL,"
        " project_id TEXT NOT NULL DEFAULT '', runtime TEXT NOT NULL DEFAULT 'local',"
        " image TEXT NOT NULL DEFAULT '', cmd TEXT NOT NULL DEFAULT '',"
        " limits_json TEXT NOT NULL DEFAULT '{}', network_mode TEXT NOT NULL DEFAULT 'disabled',"
        " network_json TEXT NOT NULL DEFAULT '{}', status TEXT NOT NULL DEFAULT 'ok',"
        " exit_code INTEGER NOT NULL DEFAULT 0, usage_json TEXT NOT NULL DEFAULT '{}',"
        " created_at TEXT NOT NULL)")
    rid = _u.uuid4().hex
    conn.execute(
        "INSERT INTO runtime_runs(id, org_id, project_id, runtime, image, cmd, limits_json,"
        " network_mode, network_json, status, exit_code, usage_json, created_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (rid, org_id, project_id, runtime, spec.image, json.dumps(spec.cmd)[:2000],
         json.dumps(spec.limits)[:2000], spec.network.mode,
         json.dumps({"mode": spec.network.mode, "hosts": spec.network.hosts}),
         status, res.exit_code, json.dumps(res.usage)[:4000],
         datetime.now(timezone.utc).isoformat()))
    try:
        conn.commit()
    except Exception:
        pass
    return rid
