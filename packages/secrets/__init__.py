"""Genesis secret broker package (v0.4 workstream C2)."""

from __future__ import annotations

try:
    from packages.secrets.broker import SecretBroker
    from packages.secrets.providers import (
        AwsSecretsProvider,
        AzureVaultProvider,
        EnvSecretProvider,
        GcpSecretProvider,
        HttpVaultProvider,
        SecretDenyError,
        SecretProvider,
        UnavailableError,
        build_provider,
    )
except ImportError:  # server layout: packages dir itself on sys.path
    from secrets.broker import SecretBroker  # type: ignore[no-redef]
    from secrets.providers import (  # type: ignore[no-redef]
        AwsSecretsProvider,
        AzureVaultProvider,
        EnvSecretProvider,
        GcpSecretProvider,
        HttpVaultProvider,
        SecretDenyError,
        SecretProvider,
        UnavailableError,
        build_provider,
    )

__version__ = "0.4.0"

__all__ = [
    "AwsSecretsProvider",
    "AzureVaultProvider",
    "EnvSecretProvider",
    "GcpSecretProvider",
    "HttpVaultProvider",
    "SecretBroker",
    "SecretDenyError",
    "SecretProvider",
    "UnavailableError",
    "build_provider",
]
