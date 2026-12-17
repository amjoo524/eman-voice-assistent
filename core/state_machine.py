"""Central finite state machine for Eman's assistant lifecycle.

Five states: IDLE, LISTENING, THINKING, SPEAKING, ERROR.

This is the single source of truth for assistant state. UI layers (Mini Orb,
Floating Card, Main Window) bind to its signals to drive orb visuals and
status text. Audio capture / playback and the LLM backend are intentionally
decoupled; they drive transitions by calling the methods below.
"""

from __future__ import annotations

from enum import Enum, auto

from PySide6.QtCore import QObject, QTimer, Signal


class AssistantState(Enum):
    IDLE = auto()
    LISTENING = auto()
    THINKING = auto()
    SPEAKING = auto()
    ERROR = auto()


_STATE_LABELS = {
    AssistantState.IDLE: "Sukoon se tayyar",
    AssistantState.LISTENING: "Aap ki baat sun raha hoon...",
    AssistantState.THINKING: "Soch raha hoon...",
    AssistantState.SPEAKING: "Jawab de raha hoon...",
    AssistantState.ERROR: "Masla hua - dobara koshish karein",
}

_STATE_COLORS = {
    AssistantState.IDLE: "#94A3B8",        # light blue-grey
    AssistantState.LISTENING: "#00F5D4",   # bright cyan/teal
    AssistantState.THINKING: "#8B5CF6",    # purple
    AssistantState.SPEAKING: "#10B981",    # green
    AssistantState.ERROR: "#EF4444",       # red
}


class StateMachine(QObject):
    """Central FSM. Drives orb visuals and status text."""

    stateChanged = Signal(AssistantState, AssistantState)
    listeningStarted = Signal()
    listeningStopped = Signal()
    thinkingStarted = Signal()
    speakingStarted = Signal()
    speakingFinished = Signal()
    errorOccurred = Signal(str)
    recovered = Signal()
    audioLevelChanged = Signal(float)   # 0.0 - 1.0 (reactive audio level)
    statusTextChanged = Signal(str)

    # Valid transitions: from -> set of allowed target states.
    _TRANSITIONS = {
        AssistantState.IDLE: {AssistantState.LISTENING, AssistantState.ERROR},
        AssistantState.LISTENING: {
            AssistantState.THINKING,
            AssistantState.IDLE,
            AssistantState.ERROR,
        },
        AssistantState.THINKING: {
            AssistantState.SPEAKING,
            AssistantState.IDLE,
            AssistantState.ERROR,
        },
        AssistantState.SPEAKING: {AssistantState.IDLE, AssistantState.ERROR},
        AssistantState.ERROR: {AssistantState.IDLE},
    }

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._state = AssistantState.IDLE
        self._audio_level = 0.0
        self._status_text = _STATE_LABELS[AssistantState.IDLE]

        # Simulated audio reactivity for LISTENING / SPEAKING (demo).
        # Real backends call set_audio_level() directly instead of this timer.
        self._audio_timer = QTimer(self)
        self._audio_timer.setInterval(60)
        self._audio_timer.timeout.connect(self._tick_audio)

    # ------------------------------------------------------------------ properties
    @property
    def state(self) -> AssistantState:
        return self._state

    @property
    def audio_level(self) -> float:
        return self._audio_level

    @property
    def status_text(self) -> str:
        return self._status_text

    @property
    def state_color(self) -> str:
        return _STATE_COLORS[self._state]

    # ------------------------------------------------------------------ transitions
    def _enter(self, target: AssistantState, payload: str = "") -> None:
        allowed = self._TRANSITIONS.get(self._state, set())
        force = (
            target is AssistantState.ERROR
            or (target is AssistantState.IDLE and self._state is AssistantState.ERROR)
        )
        if target not in allowed and not force:
            return

        previous = self._state
        self._state = target
        self._status_text = _STATE_LABELS[target]

        if target in (AssistantState.LISTENING, AssistantState.SPEAKING):
            self._audio_timer.start()
        else:
            self._audio_timer.stop()
            if self._state not in (AssistantState.LISTENING, AssistantState.SPEAKING):
                self._audio_level = 0.0
                self.audioLevelChanged.emit(0.0)

        self.stateChanged.emit(previous, target)
        self.statusTextChanged.emit(self._status_text)

        if target is AssistantState.LISTENING:
            self.listeningStarted.emit()
        if previous is AssistantState.LISTENING:
            self.listeningStopped.emit()
        if target is AssistantState.THINKING:
            self.thinkingStarted.emit()
        if target is AssistantState.SPEAKING:
            self.speakingStarted.emit()
        if previous is AssistantState.SPEAKING:
            self.speakingFinished.emit()
        if target is AssistantState.ERROR:
            self.errorOccurred.emit(payload)
        if previous is AssistantState.ERROR and target is AssistantState.IDLE:
            self.recovered.emit()

    # ------------------------------------------------------------------ public API
    def start_listening(self) -> None:
        self._enter(AssistantState.LISTENING)

    def stop_listening(self) -> None:
        if self._state is AssistantState.LISTENING:
            self._enter(AssistantState.IDLE)

    def begin_thinking(self) -> None:
        if self._state in (AssistantState.LISTENING, AssistantState.IDLE):
            self._enter(AssistantState.THINKING)

    def start_speaking(self) -> None:
        if self._state is AssistantState.THINKING:
            self._enter(AssistantState.SPEAKING)

    def finish_speaking(self) -> None:
        if self._state is AssistantState.SPEAKING:
            self._enter(AssistantState.IDLE)

    def set_error(self, message: str = "Assistant backend unavailable") -> None:
        self._enter(AssistantState.ERROR, message)

    def recover(self) -> None:
        if self._state is AssistantState.ERROR:
            self._enter(AssistantState.IDLE)

    def set_audio_level(self, level: float) -> None:
        level = max(0.0, min(1.0, float(level)))
        if abs(level - self._audio_level) > 0.01:
            self._audio_level = level
            self.audioLevelChanged.emit(level)

    # ------------------------------------------------------------------ demo audio tick
    def _tick_audio(self) -> None:
        import math
        import time

        t = time.time()
        if self._state is AssistantState.LISTENING:
            level = 0.35 + 0.45 * abs(math.sin(t * 3.0))
        elif self._state is AssistantState.SPEAKING:
            level = 0.5 + 0.4 * abs(math.sin(t * 4.5 + 1.0))
        else:
            level = 0.0
        self.set_audio_level(level)

