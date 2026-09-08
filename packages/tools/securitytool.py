"""Security tool: delegates to packages.security.scanner."""

from __future__ import annotations

from typing import Any

from .base import Tool, ToolLogger


class SecurityTool(Tool):
    """Run the source/secret scanners on a path."""

    name = "security"

    def __init__(self, logger: ToolLogger | None = None) -> None:
        self.logger = logger or ToolLogger()

    def run(self, agent: str, **kwargs: Any) -> dict[str, Any]:
        from packages.security.scanner import scan_dependencies, scan_source, secret_scan

        path = str(kwargs.get("path", "."))
        findings = scan_source(path)
        secrets = secret_scan(path)
        deps = scan_dependencies(path)
        result = {
            "path": path,
            "findings": [dict(f) for f in findings],
            "secrets": [dict(s) for s in secrets],
            "dependencies": dict(deps),
            "critical": sum(1 for f in findings if f.get("severity") == "critical"),
            "total": len(findings) + len(secrets),
        }
        self.logger.log(agent, self.name, "scan", f"{path} -> {result['total']} findings")
        return result
