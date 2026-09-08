"""LLM v3 routing + health ledger tests (v0.4 C4)."""
import pytest

from packages.llm.health import HealthLedger, ModelCapability, ModelCapabilityRegistry
from packages.llm.routing_v3 import (
    ChainExhausted,
    DowngradeRefused,
    FallbackForbidden,
    TaskSpec,
    classify_failure,
    execute_chain,
    route_v3,
    truncate_text,
)
from packages.shared.errors import BudgetExceededError, ProviderError


def _weak_registry() -> ModelCapabilityRegistry:
    reg = ModelCapabilityRegistry()
    reg._table = {
        ("google", "gemini-1.5-flash"): ModelCapability(
            "google", "gemini-1.5-flash", 1, False, 1000000, 0.0005, "fast"),
        ("openai", "gpt-4o-mini"): ModelCapability(
            "openai", "gpt-4o-mini", 1, False, 128000, 0.0006, "fast"),
    }
    return reg


# ---------------------------------------------------------------------------
# health ledger
# ---------------------------------------------------------------------------

def test_health_aggregates_math():
    ledger = HealthLedger()
    ledger.record("openai", "gpt-4o", 100.0, True, tokens=1000, cost=0.005)
    ledger.record("openai", "gpt-4o", 300.0, True, tokens=1000, cost=0.005)
    ledger.record("openai", "gpt-4o", 200.0, False, tokens=1000, cost=0.005)
    agg = ledger.aggregates()["openai/gpt-4o"]
    assert agg["samples"] == 3
    assert agg["availability"] == pytest.approx(2 / 3)
    assert agg["failure_rate"] == pytest.approx(1 / 3)
    assert agg["p50_latency"] == pytest.approx(200.0)
    assert agg["cost_1k"] == pytest.approx(0.005)  # 0.015 / 3000 * 1000
    assert agg["context_capacity"] == 128000


def test_health_load_history_missing_table_returns_zero():
    import sqlite3

    conn = sqlite3.connect(":memory:")
    assert HealthLedger().load_history(conn, "llm_usage") == 0


# ---------------------------------------------------------------------------
# route_v3 ranking
# ---------------------------------------------------------------------------

def test_route_architecture_prefers_high_reasoning():
    ranked = route_v3(TaskSpec(kind="architecture", complexity=3))
    assert ranked[0][2].startswith("high-reasoning")
    assert ranked[0][0] in ("openai", "anthropic")


def test_route_simple_refactor_prefers_cheap_fast():
    ranked = route_v3(TaskSpec(kind="refactor", complexity=0))
    assert ranked[0][2].startswith("cheap-fast")
    assert ranked[0][0] in ("google", "local")


def test_route_security_keeps_security_capable_only():
    reg = ModelCapabilityRegistry()
    ranked = route_v3(TaskSpec(kind="security", sensitivity="security"), registry=reg)
    assert ranked, "expected security-capable candidates"
    for provider, model, reason in ranked:
        cap = reg.get(provider, model)
        assert cap is not None and cap.security
    assert ranked[0][2].startswith("security-capable")


def test_route_big_repo_prefers_long_context():
    ranked = route_v3(TaskSpec(kind="general", repo_kb=True, need_ctx=500000))
    assert ranked[0][1] in ("gemini-1.5-pro", "gemini-1.5-flash")


def test_route_cost_cap_enforced():
    with pytest.raises(BudgetExceededError):
        route_v3(TaskSpec(kind="general", cost_cap=0.0 - 1e-9))
    # zero cap still admits the free local template
    ranked = route_v3(TaskSpec(kind="general", cost_cap=0.0))
    assert ranked and all(r[0] == "local" for r in ranked)


def test_route_security_only_weak_models_refused():
    with pytest.raises(DowngradeRefused):
        route_v3(TaskSpec(kind="security", sensitivity="security"),
                 registry=_weak_registry())


# ---------------------------------------------------------------------------
# recovery chain
# ---------------------------------------------------------------------------

def _stub_factory(plan: dict[tuple[str, str], list]):
    """Build a call_fn playing back per-model outcome scripts.

    Each script entry is ``("raise", exc)`` or ``("ok", value)``.
    """
    calls: list[dict] = []

    def call_fn(provider: str, model: str, **kwargs):
        calls.append({"provider": provider, "model": model, **kwargs})
        script = plan.get((provider, model), [])
        if not script:
            return {"ok": True, "model": model}
        action, payload = script.pop(0)
        if action == "raise":
            raise payload
        return payload

    call_fn.calls = calls  # type: ignore[attr-defined]
    return call_fn


def test_recovery_chain_timeout_then_secondary_then_local():
    task = TaskSpec(kind="general")
    chain = [("openai", "gpt-4o"), ("google", "gemini-1.5-flash"), ("local", "local-template")]
    stub = _stub_factory({
        ("openai", "gpt-4o"): [("raise", TimeoutError("request timed out"))],
        ("google", "gemini-1.5-flash"): [("raise", ProviderError("503 service unavailable"))],
        ("local", "local-template"): [("ok", {"text": "local answer"})],
    })
    out = execute_chain(chain, task, stub)
    assert out["provider"] == "local"
    assert out["result"] == {"text": "local answer"}
    kinds = [a.get("kind") for a in out["attempts"] if not a.get("ok")]
    assert "timeout" in kinds and "server_error" in kinds


def test_recovery_chain_rate_limited_goes_next():
    task = TaskSpec(kind="general")
    stub = _stub_factory({("openai", "gpt-4o"): [("raise", ProviderError("429 rate limit"))]})
    out = execute_chain([("openai", "gpt-4o"), ("local", "local-template")], task, stub)
    assert out["provider"] == "local"


def test_recovery_chain_context_overflow_truncates_and_retries_same_model():
    task = TaskSpec(kind="general")
    stub = _stub_factory({
        ("openai", "gpt-4o"): [("raise", ProviderError("context length too long"))],
    })

    def call_fn(provider, model, **kwargs):
        if kwargs.get("truncated"):
            return {"text": "retried ok"}
        return stub(provider, model, **kwargs)

    out = execute_chain([("openai", "gpt-4o"), ("local", "local-template")], task, call_fn)
    assert out["provider"] == "openai"
    assert out["result"] == {"text": "retried ok"}
    assert any(a.get("retry") == "truncate" for a in out["attempts"])


def test_recovery_chain_invalid_output_retries_then_moves_on():
    task = TaskSpec(kind="general")
    stub = _stub_factory({
        ("openai", "gpt-4o"): [("raise", ProviderError("malformed response: invalid output")),
                               ("raise", ProviderError("malformed response again"))],
    })
    out = execute_chain([("openai", "gpt-4o"), ("local", "local-template")], task, stub)
    assert out["provider"] == "local"
    gpt_calls = [c for c in stub.calls if c["model"] == "gpt-4o"]
    assert len(gpt_calls) == 2  # one retry on the same model, then next


def test_recovery_chain_forbid_fallback_raises_instead_of_local():
    task = TaskSpec(kind="general", forbid_fallback=True)
    stub = _stub_factory({("openai", "gpt-4o"): [("raise", TimeoutError("timed out"))]})
    with pytest.raises(FallbackForbidden):
        execute_chain([("openai", "gpt-4o"), ("local", "local-template")], task, stub)


def test_recovery_chain_security_with_only_weak_models_refused():
    task = TaskSpec(kind="security", sensitivity="security")
    stub = _stub_factory({})
    with pytest.raises(DowngradeRefused):
        execute_chain([("google", "gemini-1.5-flash"), ("openai", "gpt-4o-mini")],
                      task, stub)
    assert stub.calls == []  # refused before any call


def test_recovery_chain_exhausted_raises():
    task = TaskSpec(kind="general")
    stub = _stub_factory({("openai", "gpt-4o"): [("raise", ProviderError("boom"))]})
    with pytest.raises(ChainExhausted):
        execute_chain([("openai", "gpt-4o")], task, stub)


def test_classify_and_truncate_helpers():
    assert classify_failure(TimeoutError("timed out")) == "timeout"
    assert classify_failure(ProviderError("429 too many requests")) == "rate_limited"
    assert classify_failure(ValueError("just odd")) == "unknown"
    long_text = "x" * 20000
    assert len(truncate_text(long_text, 1000)) < len(long_text)
    assert truncate_text("short") == "short"
