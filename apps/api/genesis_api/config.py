"""Environment-based application settings.

Intentionally avoids the ``pydantic-settings`` dependency and reads
configuration from ``os.environ`` so the service runs on stdlib +
fastapi + pydantic + python-jose only.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _get_str(name: str, default: str) -> str:
    value = os.environ.get(name, default)
    return value if value != "" else default


def _get_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "")
    if raw is None or str(raw).strip() == "":
        return default
    try:
        return int(str(raw).strip())
    except ValueError:
        return default


def _get_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "")
    if raw is None or str(raw).strip() == "":
        return default
    try:
        return float(str(raw).strip())
    except ValueError:
        return default


def _get_list(name: str, default: list[str]) -> list[str]:
    raw = os.environ.get(name, "")
    if raw is None or str(raw).strip() == "":
        return list(default)
    parts = [p.strip() for p in str(raw).split(",")]
    return [p for p in parts if p]


@dataclass
class Settings:
    """Runtime configuration loaded from environment variables."""

    secret_key: str = "change-me-in-production-min-32-chars"
    database_url: str = "sqlite:///./genesis.db"
    cors_origins: list[str] = field(default_factory=lambda: ["http://localhost:3000"])
    api_title: str = "Genesis AI Software Factory"
    api_version: str = "0.1.0"
    log_level: str = "INFO"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60 * 24
    password_hash_iters: int = 260000
    rate_limit_per_minute: int = 60
    rate_limit_login_per_minute: int = 30
    budget_default_limit_usd: float = 100.0
    budget_default_period: str = "monthly"
    default_model: str = "genesis-default"
    default_provider: str = "local"
    request_body_max_bytes: int = 2 * 1024 * 1024
    oauth_github_client_id: str = ""
    oauth_github_client_secret: str = ""
    oauth_google_client_id: str = ""
    oauth_google_client_secret: str = ""
    oauth_redirect_base: str = "http://localhost:8000/api/v1/auth/oauth"
    llm_request_timeout_s: int = 30

    @classmethod
    def from_env(cls) -> "Settings":
        """Build settings from the current process environment."""
        return cls(
            secret_key=_get_str("SECRET_KEY", "change-me-in-production-min-32-chars"),
            database_url=_get_str("DATABASE_URL", "sqlite:///./genesis.db"),
            cors_origins=_get_list("CORS_ORIGINS", ["http://localhost:3000"]),
            api_title=_get_str("API_TITLE", "Genesis AI Software Factory"),
            api_version=_get_str("API_VERSION", "0.1.0"),
            log_level=_get_str("LOG_LEVEL", "INFO").upper(),
            jwt_algorithm=_get_str("JWT_ALGORITHM", "HS256"),
            access_token_expire_minutes=_get_int("ACCESS_TOKEN_EXPIRE_MINUTES", 60 * 24),
            password_hash_iters=_get_int("PASSWORD_HASH_ITERS", 260000),
            rate_limit_per_minute=_get_int("RATE_LIMIT_PER_MINUTE", 60),
            rate_limit_login_per_minute=_get_int("RATE_LIMIT_LOGIN_PER_MINUTE", 30),
            budget_default_limit_usd=_get_float("BUDGET_DEFAULT_LIMIT_USD", 100.0),
            budget_default_period=_get_str("BUDGET_DEFAULT_PERIOD", "monthly"),
            default_model=_get_str("DEFAULT_MODEL", "genesis-default"),
            default_provider=_get_str("DEFAULT_PROVIDER", "local"),
            request_body_max_bytes=_get_int("REQUEST_BODY_MAX_BYTES", 2 * 1024 * 1024),
            oauth_github_client_id=_get_str("OAUTH_GITHUB_CLIENT_ID", ""),
            oauth_github_client_secret=_get_str("OAUTH_GITHUB_CLIENT_SECRET", ""),
            oauth_google_client_id=_get_str("OAUTH_GOOGLE_CLIENT_ID", ""),
            oauth_google_client_secret=_get_str("OAUTH_GOOGLE_CLIENT_SECRET", ""),
            oauth_redirect_base=_get_str("OAUTH_REDIRECT_BASE", "http://localhost:8000/api/v1/auth/oauth"),
            llm_request_timeout_s=_get_int("LLM_REQUEST_TIMEOUT_S", 30),
        )


settings = Settings.from_env()


def get_settings() -> Settings:
    """Return the module-level settings singleton."""
    return settings


def reload_settings() -> Settings:
    """Re-read settings from the environment (useful in tests)."""
    global settings
    settings = Settings.from_env()
    return settings
