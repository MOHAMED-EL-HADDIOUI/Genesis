"""Versioned agent registry (v0.3 B2).

Merges the static data in ``packages.agents.registry`` with a version
dimension (default ``"1.0"``). Import is defensive (try/except fallback)
so the package stays importable even when the agents package moves.
"""

from __future__ import annotations

from typing import Any

try:  # canonical path (repo root on sys.path)
    from packages.agents.registry import AGENTS as _BASE_AGENTS
except ImportError:  # pragma: no cover - fallback when packages/ is on sys.path
    try:
        from agents.registry import AGENTS as _BASE_AGENTS  # type: ignore[no-redef]
    except ImportError:
        _BASE_AGENTS = {}  # type: ignore[assignment]

DEFAULT_VERSION = "1.0"


class AgentRegistry:
    """Versioned view over the factory agent specs."""

    def __init__(self, versions: dict[str, list[str]] | None = None) -> None:
        # Every known agent starts with a single "1.0" version; callers may
        # pass extra versions (e.g. {"planner": ["1.0", "1.1"]}).
        self._versions: dict[str, list[str]] = {}
        for name in _BASE_AGENTS:
            self._versions[str(name)] = ["1.0"]
        for name, vers in (versions or {}).items():
            if name in self._versions:
                merged = list(dict.fromkeys([*self._versions[name], *vers]))
                self._versions[name] = merged
            else:
                self._versions[name] = list(vers)

    def names(self) -> list[str]:
        """Return sorted registered agent names."""
        return sorted(self._versions.keys())

    def list_versions(self, name: str) -> list[str]:
        """Return known versions for ``name`` (raises KeyError if unknown)."""
        try:
            return list(self._versions[str(name)])
        except KeyError:
            raise KeyError(f"unknown agent: {name!r}") from None

    def get(self, name: str, version: str = DEFAULT_VERSION) -> dict[str, Any]:
        """Return the spec for ``name`` stamped with ``version``.

        Unknown versions fall back to the base spec but keep the
        requested version label so callers can seed new prompt rows.
        """
        key = str(name)
        try:
            spec = dict(_BASE_AGENTS[key])
        except KeyError:
            raise KeyError(f"unknown agent: {name!r}") from None
        spec["version"] = str(version)
        return spec


# Convenience singleton mirroring the factory's 22 agents.
registry = AgentRegistry()


def get_agent(name: str, version: str = DEFAULT_VERSION) -> dict[str, Any]:
    """Return the versioned spec for ``name``."""
    return registry.get(name, version)


def list_agents() -> list[str]:
    """Return sorted registered agent names."""
    return registry.names()


def list_versions(name: str) -> list[str]:
    """Return known versions for ``name``."""
    return registry.list_versions(name)


__all__ = [
    "DEFAULT_VERSION",
    "AgentRegistry",
    "registry",
    "get_agent",
    "list_agents",
    "list_versions",
]
