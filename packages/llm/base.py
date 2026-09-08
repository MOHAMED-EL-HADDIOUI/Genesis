"""LLM provider abstraction."""

from __future__ import annotations

import abc
from dataclasses import dataclass, field


@dataclass
class ChatMessage:
    """One chat message in provider-agnostic form."""

    role: str
    content: str
    name: str = ""


@dataclass
class ChatResult:
    """Result returned by every provider."""

    text: str
    model: str
    provider: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    meta: dict[str, str] = field(default_factory=dict)


def estimate_tokens(text: str) -> int:
    """Cheap token estimate (~4 chars per token, minimum 1)."""
    if not text:
        return 1
    return max(1, len(text) // 4)


class LLMProvider(abc.ABC):
    """Abstract LLM provider."""

    name: str = "base"
    model: str = "unknown"

    @property
    @abc.abstractmethod
    def capabilities(self) -> set[str]:
        """Capability tags, e.g. {'reasoning', 'cheap', 'fast', 'security'}."""
        raise NotImplementedError

    @property
    @abc.abstractmethod
    def cost_per_1k_tokens(self) -> float:
        """Blended USD cost per 1k tokens (in+out averaged)."""
        raise NotImplementedError

    @abc.abstractmethod
    def chat(self, messages: list[ChatMessage], *, max_tokens: int = 1024) -> ChatResult:
        """Send chat messages and return the completion."""
        raise NotImplementedError

    def complete(self, prompt: str, *, max_tokens: int = 1024) -> ChatResult:
        """Convenience single-prompt completion."""
        return self.chat([ChatMessage(role="user", content=prompt)], max_tokens=max_tokens)
