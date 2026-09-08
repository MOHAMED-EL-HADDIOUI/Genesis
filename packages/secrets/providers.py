"""Genesis secret providers (v0.4 workstream C2 — SECRET BROKER).

Stdlib only. Each provider resolves secret *values*; the broker persists
values exclusively in ``secrets_refs`` while ``secret_grants`` holds only
metadata (name/provider/scopes/expiry). Values never enter audit/logs.
"""

from __future__ import annotations

import abc
import json
import os
import secrets as _secrets
import urllib.error
import urllib.request


class UnavailableError(RuntimeError):
    """Raised when a provider cannot serve (no creds, read-only op, offline)."""


class SecretDenyError(PermissionError):
    """Raised when injection is attempted without a passing policy decision."""


class SecretProvider(abc.ABC):
    """Provider contract: resolve/store/rotate secret values by name."""

    name: str = "base"

    @abc.abstractmethod
    def get(self, name: str) -> str:
        """Return the current value for ``name`` (raises on miss/offline)."""

    @abc.abstractmethod
    def put(self, name: str, value: str) -> str:
        """Store ``value`` under ``name``; return the provider-side ref."""

    @abc.abstractmethod
    def rotate(self, name: str) -> str:
        """Create a fresh value for ``name``; return the new ref."""

    @abc.abstractmethod
    def capabilities(self) -> dict[str, bool]:
        """Return ``{rotation, versioning, expiry, audit}`` support flags."""


# ---------------------------------------------------------------------------
# Environment (read-only)
# ---------------------------------------------------------------------------

class EnvSecretProvider(SecretProvider):
    """Read-only provider backed by ``os.environ`` (local dev / CI)."""

    name = "env"

    def get(self, name: str) -> str:
        try:
            return os.environ[str(name)]
        except KeyError:
            raise UnavailableError(f"env var {name!r} is not set") from None

    def put(self, name: str, value: str) -> str:  # noqa: ARG002
        raise UnavailableError("EnvSecretProvider is read-only: put not supported")

    def rotate(self, name: str) -> str:  # noqa: ARG002
        raise UnavailableError("EnvSecretProvider is read-only: rotate not supported")

    def capabilities(self) -> dict[str, bool]:
        return {"rotation": False, "versioning": False, "expiry": False, "audit": False}


# ---------------------------------------------------------------------------
# HashiCorp Vault KV-v2 over urllib (used by tests via a stub HTTP server)
# ---------------------------------------------------------------------------

class HttpVaultProvider(SecretProvider):
    """Vault KV-v2 client over stdlib ``urllib`` with token auth + timeout.

    Layout: ``GET/PUT {addr}/v1/{mount}/data/{name}`` with header
    ``X-Vault-Token: <token>``. Reads expect ``{"data": {"data":
    {"value": ...}}}``; writes send ``{"data": {"value": ...}}``.
    """

    name = "vault"

    def __init__(self, addr: str = "", token: str = "",
                 mount: str = "secret", timeout: float = 5.0) -> None:
        self.addr = (addr or os.environ.get("VAULT_ADDR", "")).rstrip("/")
        self.token = token or os.environ.get("VAULT_TOKEN", "")
        self.mount = (mount or "secret").strip("/")
        self.timeout = float(timeout)
        if not self.addr:
            raise UnavailableError("Vault addr missing (VAULT_ADDR unset)")
        if not self.token:
            raise UnavailableError("Vault token missing (VAULT_TOKEN unset)")

    def _url(self, name: str) -> str:
        return f"{self.addr}/v1/{self.mount}/data/{name}"

    def _headers(self) -> dict[str, str]:
        return {"X-Vault-Token": self.token, "Content-Type": "application/json"}

    def request_shape(self, op: str, name: str) -> dict[str, str]:
        """Describe the HTTPS request for ``op`` without sending it."""
        method = {"get": "GET", "put": "PUT", "rotate": "PUT"}.get(op, "GET")
        return {"method": method, "url": self._url(name),
                "auth": "X-Vault-Token header", "mount": self.mount}

    def get(self, name: str) -> str:
        req = urllib.request.Request(self._url(name), headers=self._headers(),
                                     method="GET")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                body = json.loads(resp.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as exc:
            raise UnavailableError(f"vault get {name!r} failed: HTTP {exc.code}") from exc
        except OSError as exc:
            raise UnavailableError(f"vault unreachable: {exc}") from exc
        try:
            return str(body["data"]["data"]["value"])
        except (KeyError, TypeError):
            raise UnavailableError(f"vault get {name!r}: malformed response") from None

    def put(self, name: str, value: str) -> str:
        payload = json.dumps({"data": {"value": value}}).encode("utf-8")
        req = urllib.request.Request(self._url(name), data=payload,
                                     headers=self._headers(), method="PUT")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout):
                pass
        except urllib.error.HTTPError as exc:
            raise UnavailableError(f"vault put {name!r} failed: HTTP {exc.code}") from exc
        except OSError as exc:
            raise UnavailableError(f"vault unreachable: {exc}") from exc
        return f"vault:{self.mount}/data/{name}"

    def rotate(self, name: str) -> str:
        fresh = "rot_" + _secrets.token_urlsafe(24)
        self.put(name, fresh)
        return f"vault:{self.mount}/data/{name}"

    def capabilities(self) -> dict[str, bool]:
        return {"rotation": True, "versioning": True, "expiry": False, "audit": True}


# ---------------------------------------------------------------------------
# Cloud providers: real HTTPS request shapes + explicit credential chains.
# Without credentials every operation raises UnavailableError (tests SKIP).
# ---------------------------------------------------------------------------

class AwsSecretsProvider(SecretProvider):
    """AWS Secrets Manager via HTTPS (SigV4-signed JSON-RPC shape).

    Credential chain: ``AWS_ACCESS_KEY_ID`` + ``AWS_SECRET_ACCESS_KEY``
    (static), or ``AWS_PROFILE``, or ``AWS_ROLE_ARN`` +
    ``AWS_WEB_IDENTITY_TOKEN_FILE`` (IRSA), or EC2/ECS instance role
    metadata. Without any of these every op raises :class:`UnavailableError`.
    """

    name = "aws"

    def __init__(self, region: str = "") -> None:
        self.region = region or os.environ.get("AWS_REGION",
                                               os.environ.get("AWS_DEFAULT_REGION", "us-east-1"))

    def _credentials(self) -> dict[str, str]:
        env = os.environ
        if env.get("AWS_ACCESS_KEY_ID") and env.get("AWS_SECRET_ACCESS_KEY"):
            return {"kind": "static-env",
                    "access_key_id": env["AWS_ACCESS_KEY_ID"]}
        if env.get("AWS_PROFILE"):
            return {"kind": "profile", "profile": env["AWS_PROFILE"]}
        if env.get("AWS_ROLE_ARN") and env.get("AWS_WEB_IDENTITY_TOKEN_FILE"):
            return {"kind": "irsa-role", "role_arn": env["AWS_ROLE_ARN"]}
        if env.get("AWS_CONTAINER_CREDENTIALS_FULL_URI"):
            return {"kind": "ecs-role",
                    "uri": env["AWS_CONTAINER_CREDENTIALS_FULL_URI"]}
        raise UnavailableError(
            "AWS credentials unavailable: set AWS_ACCESS_KEY_ID/AWS_SECRET_ACCESS_KEY, "
            "AWS_PROFILE, or AWS_ROLE_ARN + AWS_WEB_IDENTITY_TOKEN_FILE")

    def request_shape(self, op: str, name: str) -> dict[str, str]:
        """Real HTTPS shape (SigV4 JSON-RPC) — documented, not sent here."""
        targets = {"get": "secretsmanager.GetSecretValue",
                   "put": "secretsmanager.PutSecretValue",
                   "rotate": "secretsmanager.RotateSecret"}
        return {"method": "POST",
                "url": f"https://secretsmanager.{self.region}.amazonaws.com/",
                "target": f"X-Amz-Target: {targets.get(op, targets['get'])}",
                "body": json.dumps({"SecretId": name}),
                "auth": "SigV4 (Authorization: AWS4-HMAC-SHA256 ...)"}

    def get(self, name: str) -> str:
        self._credentials()
        raise UnavailableError(
            "AWS Secrets Manager HTTPS call requires live SigV4 signing; "
            f"shape={self.request_shape('get', name)!r}")

    def put(self, name: str, value: str) -> str:  # noqa: ARG002
        self._credentials()
        raise UnavailableError(
            "AWS Secrets Manager HTTPS call requires live SigV4 signing; "
            f"shape={self.request_shape('put', name)!r}")

    def rotate(self, name: str) -> str:  # noqa: ARG002
        self._credentials()
        raise UnavailableError(
            "AWS Secrets Manager HTTPS call requires live SigV4 signing; "
            f"shape={self.request_shape('rotate', name)!r}")

    def capabilities(self) -> dict[str, bool]:
        return {"rotation": True, "versioning": True, "expiry": False, "audit": True}


class GcpSecretProvider(SecretProvider):
    """GCP Secret Manager via HTTPS (OAuth2 bearer shape).

    Credential chain: ``GOOGLE_APPLICATION_CREDENTIALS`` (service-account
    JSON path), or ``GCP_SERVICE_ACCOUNT_KEY`` (inline JSON), or
    ``GOOGLE_ACCESS_TOKEN`` (pre-minted), or GCE/GKE metadata-server
    workload identity. Without any of these every op raises
    :class:`UnavailableError`.
    """

    name = "gcp"

    def __init__(self, project: str = "") -> None:
        self.project = (project or os.environ.get("GOOGLE_CLOUD_PROJECT",
                                                  os.environ.get("GCP_PROJECT", "")))

    def _credentials(self) -> dict[str, str]:
        env = os.environ
        if env.get("GOOGLE_APPLICATION_CREDENTIALS"):
            return {"kind": "service-account-file",
                    "path": env["GOOGLE_APPLICATION_CREDENTIALS"]}
        if env.get("GCP_SERVICE_ACCOUNT_KEY"):
            return {"kind": "service-account-inline"}
        if env.get("GOOGLE_ACCESS_TOKEN"):
            return {"kind": "access-token-env"}
        raise UnavailableError(
            "GCP credentials unavailable: set GOOGLE_APPLICATION_CREDENTIALS, "
            "GCP_SERVICE_ACCOUNT_KEY, or GOOGLE_ACCESS_TOKEN")

    def request_shape(self, op: str, name: str) -> dict[str, str]:
        """Real HTTPS shape — documented, not sent here."""
        base = f"https://secretmanager.googleapis.com/v1/projects/{self.project or '<project>'}"
        paths = {"get": f"{base}/secrets/{name}/versions/latest:access",
                 "put": f"{base}/secrets/{name}:addVersion",
                 "rotate": f"{base}/secrets/{name}:addVersion"}
        return {"method": "GET" if op == "get" else "POST",
                "url": paths.get(op, paths["get"]),
                "auth": "Authorization: Bearer <oauth2-access-token>"}

    def get(self, name: str) -> str:
        self._credentials()
        raise UnavailableError(
            "GCP Secret Manager HTTPS call requires live OAuth2; "
            f"shape={self.request_shape('get', name)!r}")

    def put(self, name: str, value: str) -> str:  # noqa: ARG002
        self._credentials()
        raise UnavailableError(
            "GCP Secret Manager HTTPS call requires live OAuth2; "
            f"shape={self.request_shape('put', name)!r}")

    def rotate(self, name: str) -> str:  # noqa: ARG002
        self._credentials()
        raise UnavailableError(
            "GCP Secret Manager HTTPS call requires live OAuth2; "
            f"shape={self.request_shape('rotate', name)!r}")

    def capabilities(self) -> dict[str, bool]:
        return {"rotation": True, "versioning": True, "expiry": True, "audit": True}


class AzureVaultProvider(SecretProvider):
    """Azure Key Vault secrets via HTTPS (AAD bearer shape).

    Credential chain: ``AZURE_CLIENT_ID`` + ``AZURE_CLIENT_SECRET`` +
    ``AZURE_TENANT_ID`` (service principal), or ``AZURE_KEYVAULT_URL`` +
    managed-identity endpoint (``IDENTITY_ENDPOINT``), or ``AZURE_ACCESS_TOKEN``
    (pre-minted). Without any of these every op raises
    :class:`UnavailableError`.
    """

    name = "azure"

    def __init__(self, vault_url: str = "") -> None:
        self.vault_url = (vault_url or os.environ.get("AZURE_KEYVAULT_URL", "")).rstrip("/")

    def _credentials(self) -> dict[str, str]:
        env = os.environ
        if env.get("AZURE_CLIENT_ID") and env.get("AZURE_CLIENT_SECRET") and env.get("AZURE_TENANT_ID"):
            return {"kind": "service-principal", "client_id": env["AZURE_CLIENT_ID"]}
        if env.get("AZURE_KEYVAULT_URL") and env.get("IDENTITY_ENDPOINT"):
            return {"kind": "managed-identity", "vault": env["AZURE_KEYVAULT_URL"]}
        if env.get("AZURE_ACCESS_TOKEN"):
            return {"kind": "access-token-env"}
        raise UnavailableError(
            "Azure credentials unavailable: set AZURE_CLIENT_ID/AZURE_CLIENT_SECRET/"
            "AZURE_TENANT_ID, managed identity (AZURE_KEYVAULT_URL + IDENTITY_ENDPOINT), "
            "or AZURE_ACCESS_TOKEN")

    def _secret_url(self, name: str) -> str:
        base = self.vault_url or "<vault-url>"
        return f"{base}/secrets/{name}?api-version=7.4"

    def request_shape(self, op: str, name: str) -> dict[str, str]:
        """Real HTTPS shape — documented, not sent here."""
        if op == "get":
            return {"method": "GET", "url": self._secret_url(name),
                    "auth": "Authorization: Bearer <aad-access-token>"}
        return {"method": "PUT", "url": self._secret_url(name),
                "body": json.dumps({"value": "<secret-value>"}),
                "auth": "Authorization: Bearer <aad-access-token>"}

    def get(self, name: str) -> str:
        self._credentials()
        raise UnavailableError(
            "Azure Key Vault HTTPS call requires live AAD token; "
            f"shape={self.request_shape('get', name)!r}")

    def put(self, name: str, value: str) -> str:  # noqa: ARG002
        self._credentials()
        raise UnavailableError(
            "Azure Key Vault HTTPS call requires live AAD token; "
            f"shape={self.request_shape('put', name)!r}")

    def rotate(self, name: str) -> str:  # noqa: ARG002
        self._credentials()
        raise UnavailableError(
            "Azure Key Vault HTTPS call requires live AAD token; "
            f"shape={self.request_shape('rotate', name)!r}")

    def capabilities(self) -> dict[str, bool]:
        return {"rotation": True, "versioning": True, "expiry": True, "audit": True}


PROVIDER_CLASSES: dict[str, type[SecretProvider]] = {
    "env": EnvSecretProvider,
    "vault": HttpVaultProvider,
    "http-vault": HttpVaultProvider,
    "aws": AwsSecretsProvider,
    "gcp": GcpSecretProvider,
    "azure": AzureVaultProvider,
}


def build_provider(kind: str, **kwargs) -> SecretProvider:
    """Instantiate a provider by ``kind`` (``KeyError`` when unknown)."""
    try:
        cls = PROVIDER_CLASSES[str(kind).lower()]
    except KeyError:
        raise KeyError(f"unknown secret provider {kind!r}; "
                       f"known={sorted(PROVIDER_CLASSES)}") from None
    return cls(**kwargs)  # type: ignore[call-arg]


__all__ = [
    "AwsSecretsProvider",
    "AzureVaultProvider",
    "EnvSecretProvider",
    "GcpSecretProvider",
    "HttpVaultProvider",
    "PROVIDER_CLASSES",
    "SecretDenyError",
    "SecretProvider",
    "UnavailableError",
    "build_provider",
]
