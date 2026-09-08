"""LLM routing v3: capability-aware ranking + recovery chain (v0.4 C4).

Ranking rules:

- ``kind == "architecture"`` (or ``complexity >= 2``) → high-reasoning first.
- simple refactor (``kind == "refactor"`` and ``complexity <= 1``) → cheap fast first.
- ``sensitivity == "security"`` → security-capable reasoning models only;
  never downgrades (raises :class:`DowngradeRefused`).
- big-repo (``repo_kb`` or large ``need_ctx``) → long-context first.
- ``cost_cap`` enforced as a hard filter (raises ``BudgetExceededError``).
- ``policy.forbid_fallback`` (explicit flag) forces a raise instead of
  falling back to the local template.

The recovery executor walks Primary → Secondary → Tertiary → Local with
per-failure handling: timeout / 429 / 5xx → next; invalid-output → retry
once then next; context-overflow → truncate + retry once; partial /
tool-fail → next. Stdlib only.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

try:
    from packages.shared.errors import BudgetExceededError, GenesisError
except ImportError:  # packages/ dir on sys.path (server boot)
    from shared.errors import BudgetExceededError, GenesisError  # type: ignore[no-redef]

try:
    from .health import HealthLedger, ModelCapability, ModelCapabilityRegistry
except ImportError:  # pragma: no cover
    from packages.llm.health import HealthLedger, ModelCapability, ModelCapabilityRegistry  # type: ignore[no-redef]


class DowngradeRefused(GenesisError):
    """A security-sensitive task would have to use a non-capable model."""

    code = "downgrade_refused"


class FallbackForbidden(GenesisError):
    """Policy forbids falling back to the local template."""

    code = "fallback_forbidden"


class ChainExhausted(GenesisError):
    """Every entry of the recovery chain failed."""

    code = "chain_exhausted"


@dataclass
class TaskSpec:
    """Routing requirements for one completion."""

    kind: str = "general"
    complexity: int = 0  # 0-3 scale
    sensitivity: str = "normal"  # normal | security
    repo_kb: bool = False
    need_ctx: int = 0  # required context tokens
    cost_cap: float | None = None  # max blended USD per 1k tokens
    latency_class: str | None = None  # fast | standard | slow
    forbid_fallback: bool = False


def _is_security(task: TaskSpec) -> bool:
    return str(task.sensitivity or "").lower() == "security" or str(task.kind or "").lower() == "security"


def _fits_budget(cap: ModelCapability, task: TaskSpec) -> bool:
    if task.cost_cap is None:
        return True
    try:
        return float(cap.cost_1k) <= float(task.cost_cap)
    except (TypeError, ValueError):
        return True


def route_v3(task: TaskSpec,
             health: HealthLedger | dict | None = None,
             registry: ModelCapabilityRegistry | None = None) -> list[tuple[str, str, str]]:
    """Rank ``(provider, model, reason)`` best-first for ``task``.

    Raises :class:`DowngradeRefused` when a security task has no
    security-capable candidate, and ``BudgetExceededError`` when nothing
    fits ``cost_cap``. ``health`` (ledger or aggregates dict) is used only
    as a tie-breaker: failing models sort last.
    """
    reg = registry or ModelCapabilityRegistry()
    cands = list(reg.all())
    if not cands:
        raise ChainExhausted("no models registered", details={"kind": task.kind})

    if _is_security(task):
        cands = [c for c in cands if c.security]
        if not cands:
            raise DowngradeRefused(
                "security task requires a security-capable model; none available",
                details={"kind": task.kind, "sensitivity": task.sensitivity},
            )

    if task.need_ctx and task.need_ctx > 0:
        fitting = [c for c in cands if c.context >= int(task.need_ctx)]
        if fitting:  # long-context filter only when something fits
            cands = fitting

    budgeted = [c for c in cands if _fits_budget(c, task)]
    if not budgeted:
        raise BudgetExceededError(
            f"no model fits cost_cap={task.cost_cap}",
            details={"kind": task.kind, "cost_cap": task.cost_cap},
        )
    cands = budgeted

    # Failure tie-breaker from health aggregates (best-effort).
    fail_rate: dict[tuple[str, str], float] = {}
    try:
        aggs = health.aggregates() if isinstance(health, HealthLedger) else (health or {})
        for key, agg in dict(aggs).items():
            prov, _, mod = str(key).partition("/")
            fail_rate[(prov, mod)] = float(agg.get("failure_rate", 0.0) or 0.0)
    except Exception:
        fail_rate = {}

    kind = str(task.kind or "").lower()
    cplx = max(0, min(3, int(task.complexity or 0)))
    big_repo = bool(task.repo_kb) or int(task.need_ctx or 0) >= 100000

    def sort_key(c: ModelCapability):
        unhealthy = fail_rate.get((c.provider, c.model), 0.0)
        fast_bonus = 0 if c.latency_class == "fast" else 1
        if task.latency_class == "fast":
            return (unhealthy, fast_bonus, c.cost_1k, -c.reasoning)
        if kind == "architecture" or cplx >= 2:
            return (unhealthy, -c.reasoning, c.cost_1k)
        if kind == "refactor" and cplx <= 1:
            return (unhealthy, fast_bonus, c.cost_1k, -c.reasoning)
        if _is_security(task):
            return (unhealthy, -c.reasoning, -c.context)
        if big_repo:
            return (unhealthy, -c.context, -c.reasoning, c.cost_1k)
        return (unhealthy, -c.reasoning, c.cost_1k)

    ranked = sorted(cands, key=sort_key)
    out: list[tuple[str, str, str]] = []
    for c in ranked:
        if kind == "architecture" or cplx >= 2:
            reason = f"high-reasoning (reasoning={c.reasoning})"
        elif kind == "refactor" and cplx <= 1:
            reason = f"cheap-fast (cost_1k={c.cost_1k}, latency={c.latency_class})"
        elif _is_security(task):
            reason = f"security-capable reasoning (reasoning={c.reasoning})"
        elif big_repo:
            reason = f"long-context (context={c.context})"
        else:
            reason = f"balanced (reasoning={c.reasoning}, cost_1k={c.cost_1k})"
        out.append((c.provider, c.model, reason))
    return out


# ---------------------------------------------------------------------------
# failure classification + recovery chain
# ---------------------------------------------------------------------------

_FAILURE_HINTS: list[tuple[str, tuple[str, ...]]] = [
    ("timeout", ("timeout", "timed out", "deadline exceeded", "timedout")),
    ("rate_limited", ("429", "rate limit", "rate_limit", "too many requests", "quota")),
    ("server_error", ("500", "502", "503", "504", "internal error", "bad gateway",
                      "service unavailable", "server error")),
    ("invalid_output", ("invalid output", "malformed", "schema", "validation",
                        "parse error", "could not parse", "bad output")),
    ("context_overflow", ("context", "too long", "max tokens", "context_length",
                           "token limit", "truncat")),
    ("partial", ("partial", "incomplete", "truncated response", "finish_reason")),
    ("tool_fail", ("tool", "function call", "executor", "command failed")),
]


def classify_failure(exc: BaseException) -> str:
    """Map an exception to a recovery kind string."""
    name = type(exc).__name__.lower()
    code = str(getattr(exc, "code", "") or "").lower()
    status = str(getattr(exc, "status", getattr(exc, "status_code", "")) or "")
    text = f"{name} {code} {status} {exc}".lower()
    if "timeout" in name or "timeout" in code:
        return "timeout"
    for kind, hints in _FAILURE_HINTS:
        if any(h in text for h in hints):
            return kind
    return "unknown"


def truncate_text(text: str, max_chars: int = 12000) -> str:
    """Truncate ``text`` for a context-overflow retry (head + tail)."""
    if len(text) <= max_chars:
        return text
    head = max_chars * 3 // 4
    tail = max_chars - head
    return text[:head] + "\n…[truncated for retry]…\n" + text[-tail:]


def execute_chain(chain: list[tuple[str, str] | tuple[str, str, str]],
                  task: TaskSpec,
                  call_fn: Callable[..., Any],
                  health: HealthLedger | None = None,
                  forbid_fallback: bool | None = None) -> dict[str, Any]:
    """Walk ``chain`` (Primary → Secondary → Tertiary → Local) to a result.

    ``call_fn(provider, model, **kwargs)`` performs one attempt and may
    receive ``truncated=True`` on a context-overflow retry. Returns
    ``{provider, model, result, attempts}``. Security tasks never run on a
    non-security-capable entry (:class:`DowngradeRefused`); when fallback
    is forbidden the local template is skipped and
    :class:`FallbackForbidden` is raised instead.
    """
    entries = [(c[0], c[1]) for c in chain]
    forbid = task.forbid_fallback if forbid_fallback is None else bool(forbid_fallback)
    sec = _is_security(task)
    reg = ModelCapabilityRegistry()
    if sec:
        capable = [e for e in entries
                   if (lambda cap: cap is not None and cap.security)(reg.get(e[0], e[1]))]
        if not capable:
            raise DowngradeRefused(
                "security task must not downgrade below security-capable models",
                details={"chain": [f"{p}/{m}" for p, m in entries]})
        entries = capable

    attempts: list[dict[str, Any]] = []
    last_error: BaseException | None = None
    for provider, model in entries:
        if provider == "local" and forbid:
            last_error = FallbackForbidden(
                "policy.forbid_fallback: refusing local-template fallback",
                details={"provider": provider, "model": model})
            attempts.append({"provider": provider, "model": model,
                             "kind": "forbidden", "ok": False})
            continue
        retried = False
        while True:
            try:
                result = call_fn(provider, model)
                if health is not None:
                    try:
                        health.record(provider, model, 0.0, True)
                    except Exception:
                        pass
                attempts.append({"provider": provider, "model": model, "ok": True,
                                 "retried": retried})
                return {"provider": provider, "model": model,
                        "result": result, "attempts": attempts}
            except FallbackForbidden:
                raise
            except DowngradeRefused:
                raise
            except Exception as exc:  # noqa: BLE001 - chain by design
                kind = classify_failure(exc)
                last_error = exc
                if health is not None:
                    try:
                        health.record(provider, model, 0.0, False)
                    except Exception:
                        pass
                # context-overflow → truncate + retry once on the same entry.
                if kind == "context_overflow" and not retried:
                    retried = True
                    attempts.append({"provider": provider, "model": model,
                                     "kind": kind, "ok": False, "retry": "truncate"})
                    try:
                        result = call_fn(provider, model, truncated=True)
                        attempts.append({"provider": provider, "model": model,
                                         "ok": True, "retried": True})
                        return {"provider": provider, "model": model,
                                "result": result, "attempts": attempts}
                    except Exception as exc2:  # noqa: BLE001
                        last_error = exc2
                        attempts.append({"provider": provider, "model": model,
                                         "kind": classify_failure(exc2),
                                         "ok": False})
                        break
                # invalid-output → one same-model retry, then next entry.
                if kind == "invalid_output" and not retried:
                    retried = True
                    attempts.append({"provider": provider, "model": model,
                                     "kind": kind, "ok": False, "retry": "same-model"})
                    continue
                attempts.append({"provider": provider, "model": model,
                                 "kind": kind, "ok": False})
                break
    if isinstance(last_error, (FallbackForbidden, DowngradeRefused)):
        raise last_error
    raise ChainExhausted(
        f"recovery chain exhausted after {len(attempts)} attempt(s)",
        details={"attempts": attempts,
                 "last_error": str(last_error) if last_error else ""},
    ) from last_error


__all__ = [
    "ChainExhausted",
    "DowngradeRefused",
    "FallbackForbidden",
    "TaskSpec",
    "classify_failure",
    "execute_chain",
    "route_v3",
    "truncate_text",
]
