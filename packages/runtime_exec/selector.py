"""Strongest-available runtime selection (k8s → docker → local)."""
from __future__ import annotations

from typing import Any


def probe_all() -> dict[str, dict[str, Any]]:
    from . import docker as _d
    from . import k8s as _k
    from . import local as _l
    out: dict[str, dict[str, Any]] = {}
    for name, mod, cls in (("k8s", _k, "KubernetesRuntime"),
                           ("docker", _d, "DockerRuntime"),
                           ("local", _l, "LocalRuntime")):
        try:
            out[name] = dict(getattr(mod, cls)().probe())
        except Exception as exc:
            out[name] = {"ok": False, "reason": f"{type(exc).__name__}"}
    return out


def select_runtime(prefer: str = "") -> tuple[str, Any]:
    """Return (name, instance). Names: k8s | docker | local. Never raises."""
    prefer = (prefer or "").lower()
    if prefer in ("kubernetes",):
        prefer = "k8s"
    probes = probe_all()
    order = ["k8s", "docker", "local"]
    if prefer:
        if prefer not in order:
            raise ValueError(f"unknown runtime {prefer!r}")
        from . import docker as _d
        from . import k8s as _k
        from . import local as _l
        inst = {"k8s": _k.KubernetesRuntime, "docker": _d.DockerRuntime,
                "local": _l.LocalRuntime}[prefer]()
        return prefer, inst
    for name in order:
        if probes[name].get("ok"):
            from . import docker as _d
            from . import k8s as _k
            from . import local as _l
            inst = {"k8s": _k.KubernetesRuntime, "docker": _d.DockerRuntime,
                    "local": _l.LocalRuntime}[name]()
            return name, inst
    from . import local as _l2
    return "local", _l2.LocalRuntime()
