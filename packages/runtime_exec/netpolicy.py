"""Network policy enforcement (default disabled, fail-closed)."""
from __future__ import annotations

from .base import Network, PolicyDeniedError, RunSpec


class NetworkPolicy:
    @staticmethod
    def validate(spec: RunSpec) -> Network:
        net = spec.network if isinstance(spec.network, Network) else Network.from_dict(spec.network)
        if net.mode not in ("disabled", "allowlist", "unrestricted"):
            raise PolicyDeniedError(f"unknown network mode {net.mode!r}")
        if net.mode == "allowlist" and not net.hosts:
            raise PolicyDeniedError("allowlist mode requires at least one host")
        if net.mode == "unrestricted" and not net.approved:
            raise PolicyDeniedError("unrestricted network requires policy approval")
        spec.network = net
        return net
