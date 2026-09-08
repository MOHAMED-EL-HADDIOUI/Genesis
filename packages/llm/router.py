"""Model router: capability matching, cost table, fallback, budget check."""

from __future__ import annotations

from dataclasses import dataclass, field

from packages.shared.errors import BudgetExceededError

from .base import ChatMessage, ChatResult, LLMProvider
from .providers import LocalTemplateProvider


@dataclass
class RouteRequest:
    """Routing requirements for one completion."""

    capability: str = "fast"
    max_cost_usd: float = 1.0
    max_tokens: int = 1024
    prefer: list[str] = field(default_factory=list)


COST_TABLE: dict[str, float] = {
    "openai": 0.0025,
    "anthropic": 0.003,
    "google": 0.001,
    "local": 0.0,
}


class ModelRouter:
    """Pick the cheapest capable provider, with fallback chain + budget check."""

    def __init__(self, providers: list[LLMProvider] | None = None) -> None:
        self.providers: list[LLMProvider] = providers or [LocalTemplateProvider()]

    def _candidates(self, capability: str, prefer: list[str]) -> list[LLMProvider]:
        capable = [p for p in self.providers if capability in p.capabilities]
        pool = capable or list(self.providers)
        if not prefer:
            # Cheapest capable first (stable by name).
            return sorted(pool, key=lambda p: (p.cost_per_1k_tokens, p.name))
        rank = {name: i for i, name in enumerate(prefer)}
        return sorted(pool, key=lambda p: (rank.get(p.name, len(rank)), p.cost_per_1k_tokens))

    def route(self, request: RouteRequest) -> LLMProvider:
        """Return the best provider for ``request`` or raise BudgetExceededError."""
        for provider in self._candidates(request.capability, request.prefer):
            unit = COST_TABLE.get(provider.name, provider.cost_per_1k_tokens)
            est_cost = (request.max_tokens * 2) / 1000.0 * unit
            if est_cost <= request.max_cost_usd:
                return provider
        raise BudgetExceededError(
            f"no provider fits capability={request.capability!r} within budget ${request.max_cost_usd}",
            details={"capability": request.capability, "max_cost_usd": request.max_cost_usd},
        )

    def chat_with_fallback(
        self, messages: list[ChatMessage], request: RouteRequest
    ) -> ChatResult:
        """Try candidates in order; fall back to next on failure."""
        last_error: Exception | None = None
        for provider in self._candidates(request.capability, request.prefer):
            try:
                return provider.chat(messages, max_tokens=request.max_tokens)
            except Exception as exc:  # noqa: BLE001 - fallback chain by design
                last_error = exc
                continue
        raise last_error or RuntimeError("no providers configured")
