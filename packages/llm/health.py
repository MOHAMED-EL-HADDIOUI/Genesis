"""LLM health ledger + static model capability registry (v0.4 C4).

``HealthLedger`` is in-memory first and can hydrate history from the
``model_usage``/``llm_usage`` tables when a DB handle is supplied.
``ModelCapabilityRegistry`` is a static table describing known models so
the v3 router can rank without network calls. Stdlib only.
"""

from __future__ import annotations

import statistics
import time
from dataclasses import dataclass, field


@dataclass
class ModelCapability:
    """Static capability facts for one ``(provider, model)`` pair."""

    provider: str
    model: str
    reasoning: int = 0  # 0-3 scale
    security: bool = False  # security-capable (may serve security tasks)
    context: int = 8000  # max context window (tokens)
    cost_1k: float = 0.0  # blended USD per 1k tokens
    latency_class: str = "standard"  # fast | standard | slow


#: Static capability table for known models + the offline local template.
CAPABILITIES: dict[tuple[str, str], ModelCapability] = {
    ("openai", "gpt-4o"): ModelCapability("openai", "gpt-4o", 3, True, 128000, 0.005, "standard"),
    ("openai", "gpt-4o-mini"): ModelCapability("openai", "gpt-4o-mini", 1, False, 128000, 0.0006, "fast"),
    ("anthropic", "claude-3-5-sonnet-latest"): ModelCapability(
        "anthropic", "claude-3-5-sonnet-latest", 3, True, 200000, 0.003, "standard"),
    ("anthropic", "claude-3-5-haiku-latest"): ModelCapability(
        "anthropic", "claude-3-5-haiku-latest", 1, True, 200000, 0.001, "fast"),
    ("google", "gemini-1.5-pro"): ModelCapability(
        "google", "gemini-1.5-pro", 2, False, 2000000, 0.0025, "standard"),
    ("google", "gemini-1.5-flash"): ModelCapability(
        "google", "gemini-1.5-flash", 1, False, 1000000, 0.0005, "fast"),
    ("local", "local-template"): ModelCapability(
        "local", "local-template", 0, True, 8000, 0.0, "fast"),
}


class ModelCapabilityRegistry:
    """Lookup over the static capability table (plus runtime additions)."""

    def __init__(self, extra: dict[tuple[str, str], ModelCapability] | None = None) -> None:
        self._table: dict[tuple[str, str], ModelCapability] = dict(CAPABILITIES)
        if extra:
            self._table.update(extra)

    def register(self, cap: ModelCapability) -> None:
        """Add (or override) one model entry."""
        self._table[(cap.provider, cap.model)] = cap

    def get(self, provider: str, model: str) -> ModelCapability | None:
        """Return capability facts or ``None`` when unknown."""
        return self._table.get((provider, model))

    def all(self) -> list[ModelCapability]:
        """Return all known capabilities (stable provider/model order)."""
        return sorted(self._table.values(), key=lambda c: (c.provider, c.model))

    def security_capable(self) -> list[ModelCapability]:
        """Return only security-capable models."""
        return [c for c in self.all() if c.security]


@dataclass
class _Sample:
    provider: str
    model: str
    latency_ms: float
    ok: bool
    tokens: int = 0
    cost: float = 0.0
    ts: float = field(default_factory=time.time)


class HealthLedger:
    """In-memory per-model health with optional usage-table history.

    :meth:`record` appends one call sample; :meth:`aggregates` returns
    per-model ``{availability, p50_latency, cost_1k, failure_rate,
    context_capacity, samples}``.
    """

    def __init__(self, registry: ModelCapabilityRegistry | None = None) -> None:
        self._samples: list[_Sample] = []
        self.registry = registry or ModelCapabilityRegistry()

    # -- recording ------------------------------------------------------
    def record(self, provider: str, model: str, latency_ms: float,
               ok: bool, tokens: int = 0, cost: float = 0.0) -> dict[str, object]:
        """Record one call sample; returns the recorded summary."""
        sample = _Sample(str(provider), str(model), float(latency_ms),
                         bool(ok), int(tokens), float(cost))
        self._samples.append(sample)
        return {"provider": sample.provider, "model": sample.model,
                "latency_ms": sample.latency_ms, "ok": sample.ok,
                "tokens": sample.tokens, "cost": sample.cost}

    def load_history(self, conn, table: str = "llm_usage", limit: int = 5000) -> int:
        """Best-effort hydrate from a usage table; returns rows loaded.

        Supports the ``llm_usage`` schema (provider/model/cost_usd columns)
        and the ``model_usage`` shape (provider/model/latency_ms/ok). Never
        raises: returns 0 when the table is absent.
        """
        try:
            cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        except Exception:
            return 0
        if not cols or "provider" not in cols:
            return 0
        has_latency = "latency_ms" in cols
        has_ok = "ok" in cols or "status" in cols
        has_tokens = "input_tokens" in cols and "output_tokens" in cols
        has_cost = "cost_usd" in cols or "cost" in cols
        try:
            rows = conn.execute(f"SELECT * FROM {table} ORDER BY rowid DESC LIMIT ?",
                                (int(limit),)).fetchall()
        except Exception:
            return 0
        loaded = 0
        for row in rows:
            try:
                keys = list(row.keys()) if hasattr(row, "keys") else []
                d = {k: row[k] for k in keys} if keys else dict(row)
            except Exception:
                continue
            latency = float(d.get("latency_ms", 0.0) or 0.0) if has_latency else 0.0
            if has_ok:
                raw = d.get("ok", d.get("status", 1))
                ok = raw not in (0, "0", "error", "failed", False)
            else:
                ok = True
            tokens = (int(d.get("input_tokens") or 0) + int(d.get("output_tokens") or 0)
                      if has_tokens else int(d.get("tokens") or 0))
            cost = float(d.get("cost_usd", d.get("cost", 0.0)) or 0.0) if has_cost else 0.0
            self.record(str(d.get("provider") or ""), str(d.get("model") or ""),
                        latency, ok, tokens, cost)
            loaded += 1
        return loaded

    # -- aggregates -----------------------------------------------------
    def aggregates(self) -> dict[str, dict[str, float]]:
        """Aggregate samples per ``provider/model``.

        ``cost_1k`` = total cost per 1k tokens (0 when no token counts);
        ``context_capacity`` comes from the capability registry (0 unknown).
        """
        groups: dict[str, list[_Sample]] = {}
        for s in self._samples:
            groups.setdefault(f"{s.provider}/{s.model}", []).append(s)
        out: dict[str, dict[str, float]] = {}
        for key, samples in sorted(groups.items()):
            ok_n = sum(1 for s in samples if s.ok)
            total = len(samples)
            availability = ok_n / total if total else 0.0
            lat = sorted(s.latency_ms for s in samples)
            p50 = float(statistics.median(lat)) if lat else 0.0
            toks = sum(s.tokens for s in samples)
            cost = sum(s.cost for s in samples)
            cost_1k = (cost / toks * 1000.0) if toks > 0 else 0.0
            prov, _, mod = key.partition("/")
            cap = self.registry.get(prov, mod)
            out[key] = {
                "availability": availability,
                "p50_latency": p50,
                "cost_1k": cost_1k,
                "failure_rate": 1.0 - availability,
                "context_capacity": float(cap.context if cap else 0),
                "samples": float(total),
            }
        return out


__all__ = ["CAPABILITIES", "HealthLedger", "ModelCapability", "ModelCapabilityRegistry"]
