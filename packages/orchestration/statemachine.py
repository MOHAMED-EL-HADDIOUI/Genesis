"""Project state machine: re-export canonical API states when available."""

from __future__ import annotations

try:
    from apps.api.genesis_api.state import (  # type: ignore
        ACTION_TARGETS,
        PROJECT_STATES,
        TRANSITIONS,
        assert_transition,
        can_transition,
        is_valid_state,
        next_phase,
        target_for_action,
    )
    __wrapped__ = "canonical"
except Exception:
    __wrapped__ = "local-fallback"

    PROJECT_STATES: list[str] = [
        "draft", "planned", "in_progress", "review",
        "testing", "deploying", "done", "paused", "cancelled",
    ]
    TRANSITIONS: dict[str, list[str]] = {
        "draft": ["planned", "cancelled"],
        "planned": ["in_progress", "cancelled"],
        "in_progress": ["review", "paused", "cancelled"],
        "review": ["testing", "in_progress", "paused", "cancelled"],
        "testing": ["deploying", "in_progress", "paused", "cancelled"],
        "deploying": ["done", "in_progress", "paused", "cancelled"],
        "done": [],
        "paused": ["in_progress", "planned", "cancelled"],
        "cancelled": [],
    }
    ACTION_TARGETS: dict[str, str] = {
        "run": "in_progress", "pause": "paused", "cancel": "cancelled",
        "approve": "review", "retry": "in_progress", "rollback": "planned",
    }

    def is_valid_state(state: str) -> bool:
        """Return True when ``state`` is known."""
        return state in PROJECT_STATES

    def can_transition(current: str, target: str) -> bool:
        """Return True when ``current -> target`` is allowed."""
        if current == target:
            return True
        if current not in TRANSITIONS or target not in PROJECT_STATES:
            return False
        return target in TRANSITIONS[current]

    def next_phase(current: str) -> str | None:
        """Return the default forward state after ``current``."""
        order = ["draft", "planned", "in_progress", "review", "testing", "deploying", "done"]
        if current not in order:
            return None
        idx = order.index(current)
        return order[idx + 1] if idx + 1 < len(order) else None

    def target_for_action(action: str) -> str | None:
        """Map a control action to its target state."""
        return ACTION_TARGETS.get(action)

    def assert_transition(current: str, target: str) -> None:
        """Raise ValueError when the transition is illegal."""
        if not is_valid_state(current):
            raise ValueError(f"unknown current state: {current!r}")
        if not is_valid_state(target):
            raise ValueError(f"unknown target state: {target!r}")
        if not can_transition(current, target):
            raise ValueError(
                f"illegal transition {current!r} -> {target!r}; allowed: {TRANSITIONS.get(current, [])}"
            )


__all__ = [
    "PROJECT_STATES", "TRANSITIONS", "ACTION_TARGETS", "is_valid_state",
    "can_transition", "next_phase", "target_for_action", "assert_transition",
]
