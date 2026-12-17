"""Single source of truth for Eman's assistant state machine and mode."""

from __future__ import annotations

from enum import Enum

from PySide6.QtCore import QObject, Signal


class AssistantState(str, Enum):
    """Lifecycle states for Eman's voice interaction."""

    READY = "ready"
    LISTENING = "listening"
    THINKING = "thinking"
    SPEAKING = "speaking"
    ERROR = "error"

    @property
    def string_key(self) -> str:
        """Return the localization key for this state's label."""
        return f"status.{self.value}"


class AssistantMode(str, Enum):
    """Connectivity mode options."""

    AUTO = "auto"
    ONLINE = "online"
    OFFLINE = "offline"


# Explicit state transition table — no scattered booleans.
ALLOWED_TRANSITIONS: dict[AssistantState, frozenset[AssistantState]] = {
    AssistantState.READY: frozenset({
        AssistantState.LISTENING,
        AssistantState.THINKING,
        AssistantState.SPEAKING,
        AssistantState.ERROR,
    }),
    AssistantState.LISTENING: frozenset({
        AssistantState.READY,
        AssistantState.THINKING,
        AssistantState.SPEAKING,
        AssistantState.ERROR,
    }),
    AssistantState.THINKING: frozenset({
        AssistantState.READY,
        AssistantState.SPEAKING,
        AssistantState.LISTENING,
        AssistantState.ERROR,
    }),
    AssistantState.SPEAKING: frozenset({
        AssistantState.READY,
        AssistantState.LISTENING,
        AssistantState.ERROR,
    }),
    AssistantState.ERROR: frozenset({
        AssistantState.READY,
        AssistantState.LISTENING,
    }),
}

_DEMO_CYCLE: tuple[AssistantState, ...] = (
    AssistantState.READY,
    AssistantState.LISTENING,
    AssistantState.THINKING,
    AssistantState.SPEAKING,
)


class StateMachine(QObject):
    """Manages assistant state transitions and emits Qt signals on change."""

    state_changed = Signal(object, object)  # (old_state, new_state)

    def __init__(self, initial: AssistantState = AssistantState.READY, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._state: AssistantState = initial

    @property
    def state(self) -> AssistantState:
        """Current assistant state."""
        return self._state

    def can_transition(self, target: AssistantState) -> bool:
        """Return True if transitioning from current state to target is allowed."""
        if target == self._state:
            return False
        return target in ALLOWED_TRANSITIONS.get(self._state, frozenset())

    def transition_to(self, target: AssistantState, *, force: bool = False) -> bool:
        """Transition to target state if allowed (or forced), emitting state_changed."""
        if target == self._state:
            return False
        if not force and not self.can_transition(target):
            return False
        old = self._state
        self._state = target
        self.state_changed.emit(old, target)
        return True

    def cycle_demo(self) -> AssistantState:
        """Cycle Ready -> Listening -> Thinking -> Speaking for F5 demo."""
        if self._state in _DEMO_CYCLE:
            idx = (_DEMO_CYCLE.index(self._state) + 1) % len(_DEMO_CYCLE)
            nxt = _DEMO_CYCLE[idx]
        else:
            nxt = AssistantState.READY
        self.transition_to(nxt, force=True)
        return nxt
