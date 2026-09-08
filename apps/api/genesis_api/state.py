"""Project lifecycle state machine.

Single source of truth for the deterministic project states used by the
API, workers, and UI. Every mutation goes through :func:`can_transition`
so invalid jumps fail loudly instead of corrupting pipeline state.
"""

from __future__ import annotations

PROJECT_STATES: list[str] = [
    "draft",
    "planned",
    "in_progress",
    "review",
    "testing",
    "deploying",
    "done",
    "paused",
    "cancelled",
]

#: Allowed next states for each state. Terminal states map to [].
TRANSITIONS: dict[str, list[str]] = {
    "draft": ["planned", "in_progress", "cancelled"],
    "planned": ["in_progress", "cancelled"],
    "in_progress": ["review", "paused", "cancelled"],
    "review": ["testing", "in_progress", "paused", "cancelled"],
    "testing": ["deploying", "in_progress", "paused", "cancelled"],
    "deploying": ["done", "in_progress", "paused", "cancelled"],
    "done": [],
    "paused": ["in_progress", "planned", "cancelled"],
    "cancelled": [],
}

#: Action name -> target state mapping used by the run/pause/cancel style endpoints.
ACTION_TARGETS: dict[str, str] = {
    "run": "in_progress",
    "pause": "paused",
    "cancel": "cancelled",
    "approve": "review",
    "retry": "in_progress",
    "rollback": "planned",
}

#: Public status vocabulary surfaced on project payloads. It reuses the
#: canonical lifecycle nouns (CREATED…COMPLETED plus PAUSED/CANCELLED) so
#: API consumers and pipeline watchers share one language.
STATUS_BY_STATE: dict[str, str] = {
    "draft": "CREATED",
    "planned": "REQUIREMENTS",
    "in_progress": "RUNNING",
    "review": "REVIEW",
    "testing": "TESTING",
    "deploying": "DEPLOYMENT",
    "done": "COMPLETED",
    "paused": "PAUSED",
    "cancelled": "CANCELLED",
}


def status_for_state(state: str) -> str:
    """Return the public status noun for a lifecycle ``state``."""
    return STATUS_BY_STATE.get(str(state), str(state).upper() or "UNKNOWN")


def is_valid_state(state: str) -> bool:
    """Return True when ``state`` is a known project state."""
    return state in PROJECT_STATES


def can_transition(current: str, target: str) -> bool:
    """Return True when moving from ``current`` to ``target`` is allowed.

    Same-state transitions are treated as no-ops and return True.
    Unknown states always return False.
    """
    if current == target:
        return True
    if current not in TRANSITIONS or target not in PROJECT_STATES:
        return False
    return target in TRANSITIONS[current]


def next_phase(current: str) -> str | None:
    """Return the default forward state after ``current``, if any.

    Terminal states (``done``/``cancelled``) and ``paused`` return None
    because resuming depends on history, not on a fixed successor.
    """
    order = ["draft", "planned", "in_progress", "review", "testing", "deploying", "done"]
    if current not in order:
        return None
    idx = order.index(current)
    if idx + 1 >= len(order):
        return None
    return order[idx + 1]


def target_for_action(action: str) -> str | None:
    """Map a control action (run/pause/...) to its target state."""
    return ACTION_TARGETS.get(action)


def assert_transition(current: str, target: str) -> None:
    """Raise ValueError when ``current -> target`` is not permitted."""
    if not is_valid_state(current):
        raise ValueError(f"unknown current state: {current!r}")
    if not is_valid_state(target):
        raise ValueError(f"unknown target state: {target!r}")
    if not can_transition(current, target):
        allowed = TRANSITIONS.get(current, [])
        raise ValueError(
            f"illegal transition {current!r} -> {target!r}; allowed: {allowed}"
        )
