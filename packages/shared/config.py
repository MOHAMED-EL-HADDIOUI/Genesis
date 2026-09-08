"""Environment-based shared configuration (stdlib only)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _str(name: str, default: str) -> str:
    value = os.environ.get(name, default)
    return value if value != "" else default


def _int(name: str, default: int) -> int:
    raw = os.environ.get(name, "")
    if raw is None or str(raw).strip() == "":
        return default
    try:
        return int(str(raw).strip())
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    raw = os.environ.get(name, "")
    if raw is None or str(raw).strip() == "":
        return default
    try:
        return float(str(raw).strip())
    except ValueError:
        return default


@dataclass
class Settings:
    """Shared factory settings loaded from the environment."""

    database_url: str = "sqlite:///./genesis.db"
    projects_dir: str = "generated_projects"
    audit_log_dir: str = "audit_logs"
    default_model: str = "local-template"
    default_provider: str = "local"
    budget_limit_usd: float = 100.0
    sandbox_timeout_s: int = 120
    sandbox_mem_mb: int = 512
    allowed_shell_cmds: list[str] = field(
        default_factory=lambda: ["npm", "pytest", "python", "node"]
    )

    @classmethod
    def from_env(cls) -> "Settings":
        raw_allowed = os.environ.get("GENESIS_ALLOWED_SHELL", "")
        if raw_allowed.strip():
            allowed = [p.strip() for p in raw_allowed.split(",") if p.strip()]
        else:
            allowed = ["npm", "pytest", "python", "node"]
        return cls(
            database_url=_str("DATABASE_URL", "sqlite:///./genesis.db"),
            projects_dir=_str("GENESIS_PROJECTS_DIR", "generated_projects"),
            audit_log_dir=_str("GENESIS_AUDIT_DIR", "audit_logs"),
            default_model=_str("DEFAULT_MODEL", "local-template"),
            default_provider=_str("DEFAULT_PROVIDER", "local"),
            budget_limit_usd=_float("BUDGET_LIMIT_USD", 100.0),
            sandbox_timeout_s=_int("SANDBOX_TIMEOUT_S", 120),
            sandbox_mem_mb=_int("SANDBOX_MEM_MB", 512),
            allowed_shell_cmds=allowed,
        )


settings = Settings.from_env()


def get_settings() -> Settings:
    """Return the module-level settings singleton."""
    return settings


def reload_settings() -> Settings:
    """Re-read settings from the environment."""
    global settings
    settings = Settings.from_env()
    return settings
