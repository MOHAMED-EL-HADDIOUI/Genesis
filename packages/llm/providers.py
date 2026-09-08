"""Concrete LLM providers.

Network adapters use stdlib ``urllib`` only. All adapters degrade
gracefully: without an env API key they raise :class:`ProviderError` on
``chat`` except :class:`LocalTemplateProvider`, which is deterministic
and offline.
"""

from __future__ import annotations

import hashlib
import json
import os
import urllib.request

from packages.shared.errors import ProviderError

from .base import ChatMessage, ChatResult, LLMProvider, estimate_tokens


def _post_json(url: str, payload: dict[str, object], headers: dict[str, str], timeout_s: int = 30) -> dict[str, object]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        body = resp.read().decode("utf-8", "replace")
    parsed = json.loads(body)
    if not isinstance(parsed, dict):
        raise ProviderError("unexpected provider response", details={"url": url})
    return parsed


class _HTTPChatProvider(LLMProvider):
    endpoint: str = ""
    api_key_env: str = ""
    default_model: str = ""

    def __init__(self, model: str = "", api_key: str = "") -> None:
        self.model = model or self.default_model
        self.api_key = api_key or os.environ.get(self.api_key_env, "")

    def _require_key(self) -> str:
        if not self.api_key:
            raise ProviderError(
                f"missing API key (env {self.api_key_env}) for provider {self.name}"
            )
        return self.api_key


class OpenAIAdapter(_HTTPChatProvider):
    """OpenAI Chat Completions adapter (stdlib HTTP)."""

    name = "openai"
    endpoint = "https://api.openai.com/v1/chat/completions"
    api_key_env = "OPENAI_API_KEY"
    default_model = "gpt-4o-mini"

    @property
    def capabilities(self) -> set[str]:
        return {"reasoning", "fast"}

    @property
    def cost_per_1k_tokens(self) -> float:
        return 0.0025

    def chat(self, messages: list[ChatMessage], *, max_tokens: int = 1024) -> ChatResult:
        key = self._require_key()
        payload = {
            "model": self.model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "max_tokens": max_tokens,
        }
        try:
            parsed = _post_json(
                self.endpoint, payload, {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
            )
        except ProviderError:
            raise
        except Exception as exc:
            raise ProviderError(f"openai request failed: {exc}") from exc
        try:
            text = str(parsed["choices"][0]["message"]["content"])  # type: ignore[index]
        except Exception as exc:
            raise ProviderError("malformed openai response", details={"body": str(parsed)[:500]}) from exc
        prompt = "\n".join(m.content for m in messages)
        tin, tout = estimate_tokens(prompt), estimate_tokens(text)
        cost = (tin + tout) / 1000.0 * self.cost_per_1k_tokens
        return ChatResult(text=text, model=self.model, provider=self.name,
                          input_tokens=tin, output_tokens=tout, cost_usd=cost)


class AnthropicAdapter(_HTTPChatProvider):
    """Anthropic Messages adapter (stdlib HTTP)."""

    name = "anthropic"
    endpoint = "https://api.anthropic.com/v1/messages"
    api_key_env = "ANTHROPIC_API_KEY"
    default_model = "claude-3-5-haiku-latest"

    @property
    def capabilities(self) -> set[str]:
        return {"reasoning", "security"}

    @property
    def cost_per_1k_tokens(self) -> float:
        return 0.003

    def chat(self, messages: list[ChatMessage], *, max_tokens: int = 1024) -> ChatResult:
        key = self._require_key()
        system = "\n".join(m.content for m in messages if m.role == "system")
        rest = [{"role": ("assistant" if m.role == "assistant" else "user"), "content": m.content}
                for m in messages if m.role != "system"] or [{"role": "user", "content": ""}]
        payload: dict[str, object] = {"model": self.model, "max_tokens": max_tokens, "messages": rest}
        if system:
            payload["system"] = system
        try:
            parsed = _post_json(
                self.endpoint, payload,
                {"x-api-key": key, "Content-Type": "application/json", "anthropic-version": "2023-06-01"},
            )
        except ProviderError:
            raise
        except Exception as exc:
            raise ProviderError(f"anthropic request failed: {exc}") from exc
        try:
            blocks = parsed["content"]  # type: ignore[index]
            text = "".join(b.get("text", "") for b in blocks if isinstance(b, dict))  # type: ignore[union-attr]
        except Exception as exc:
            raise ProviderError("malformed anthropic response") from exc
        prompt = "\n".join(m.content for m in messages)
        tin, tout = estimate_tokens(prompt), estimate_tokens(text)
        cost = (tin + tout) / 1000.0 * self.cost_per_1k_tokens
        return ChatResult(text=text, model=self.model, provider=self.name,
                          input_tokens=tin, output_tokens=tout, cost_usd=cost)


class GoogleAdapter(_HTTPChatProvider):
    """Google Gemini generateContent adapter (stdlib HTTP)."""

    name = "google"
    endpoint = "https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-flash:generateContent"
    api_key_env = "GOOGLE_API_KEY"
    default_model = "gemini-1.5-flash"

    @property
    def capabilities(self) -> set[str]:
        return {"cheap", "fast"}

    @property
    def cost_per_1k_tokens(self) -> float:
        return 0.001

    def chat(self, messages: list[ChatMessage], *, max_tokens: int = 1024) -> ChatResult:
        key = self._require_key()
        contents = [{"parts": [{"text": m.content}], "role": ("model" if m.role == "assistant" else "user")}
                    for m in messages]
        try:
            parsed = _post_json(
                f"{self.endpoint}?key={key}",
                {"contents": contents,
                 "generationConfig": {"maxOutputTokens": max_tokens}},
                {"Content-Type": "application/json"},
            )
        except ProviderError:
            raise
        except Exception as exc:
            raise ProviderError(f"google request failed: {exc}") from exc
        try:
            cands = parsed["candidates"]  # type: ignore[index]
            parts = cands[0]["content"]["parts"]  # type: ignore[index]
            text = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
        except Exception as exc:
            raise ProviderError("malformed google response") from exc
        prompt = "\n".join(m.content for m in messages)
        tin, tout = estimate_tokens(prompt), estimate_tokens(text)
        cost = (tin + tout) / 1000.0 * self.cost_per_1k_tokens
        return ChatResult(text=text, model=self.model, provider=self.name,
                          input_tokens=tin, output_tokens=tout, cost_usd=cost)


class LocalTemplateProvider(LLMProvider):
    """Deterministic offline generator (no network, no key).

    Produces a stable templated response derived from a SHA-256 hash of
    the prompt so tests and offline pipelines are reproducible.
    """

    name = "local"
    model = "local-template"

    @property
    def capabilities(self) -> set[str]:
        return {"cheap", "fast", "security"}

    @property
    def cost_per_1k_tokens(self) -> float:
        return 0.0

    def chat(self, messages: list[ChatMessage], *, max_tokens: int = 1024) -> ChatResult:
        prompt = "\n".join(f"{m.role}: {m.content}" for m in messages)
        digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:12]
        last_user = next((m.content for m in reversed(messages) if m.role == "user"), prompt[:500])
        text = (
            f"[local-template:{digest}] Response to request.\n"
            f"Request summary: {last_user[:400]}\n"
            f"Plan: (1) restate requirements, (2) propose design, "
            f"(3) list acceptance criteria. Ref: {digest}."
        )
        if len(text) > max_tokens * 4:
            text = text[: max_tokens * 4]
        tin, tout = estimate_tokens(prompt), estimate_tokens(text)
        return ChatResult(text=text, model=self.model, provider=self.name,
                          input_tokens=tin, output_tokens=tout, cost_usd=0.0)


def provider_from_env(name: str) -> LLMProvider:
    """Build a provider by short name (openai/anthropic/google/local)."""
    key = name.strip().lower()
    if key == "openai":
        return OpenAIAdapter()
    if key == "anthropic":
        return AnthropicAdapter()
    if key == "google":
        return GoogleAdapter()
    return LocalTemplateProvider()
