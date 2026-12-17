"""Assistant core: voice assistant state machine with stubbed audio I/O.

Owns assistant state (idle / listening / processing / speaking / error),
the live transcript and the short response text. Audio capture / playback
and the actual LLM integration are intentionally stubbed here so the UI
foundation can be built and demonstrated independently.
"""

from __future__ import annotations

from PySide6.QtCore import QObject, QTimer, Signal, Slot

from core.state_machine import AssistantState, StateMachine


class AssistantCore(QObject):
    """Central assistant model. UI layers bind to its signals."""

    stateChanged = Signal(AssistantState)
    transcriptChanged = Signal(str)
    responseChanged = Signal(str)
    errorOccurred = Signal(str)
    listeningStarted = Signal()
    listeningStopped = Signal()
    speakingStarted = Signal()
    speakingFinished = Signal()
    language_change_requested = Signal(str)   # emitted when a voice command asks to switch language

    # Voice command patterns for language switching (Roman Urdu / Hindi / English).
    _LANG_PATTERNS = {
        "urdu": "ur",
        "urdu mein": "ur",
        "urdu mein baat karo": "ur",
        "bolo urdu": "ur",
        "hindi": "hi",
        "hindi mein": "hi",
        "hindi mein baat karo": "hi",
        "bolo hindi": "hi",
        "english": "en",
        "english mein": "en",
        "bolo english": "en",
        "roman urdu": "ru",
        "roman urdu mein": "ru",
        "balti": "balti",
        "shina": "shina",
        "burushaski": "burushaski",
    }

    def __init__(self, settings) -> None:
        super().__init__()
        self._settings = settings
        self._transcript = ""
        self._response = ""

        # Central finite state machine (single source of truth for state).
        self._fsm = StateMachine(self)
        self._fsm.stateChanged.connect(self._on_fsm_state_changed)
        self._fsm.listeningStarted.connect(self.listeningStarted.emit)
        self._fsm.listeningStopped.connect(self.listeningStopped.emit)
        self._fsm.speakingStarted.connect(self.speakingStarted.emit)
        self._fsm.speakingFinished.connect(self.speakingFinished.emit)
        self._fsm.errorOccurred.connect(self.errorOccurred.emit)

        # Demo timer simulates a round-trip (listen -> think -> speak).
        self._demo_timer = QTimer(self)
        self._demo_timer.setSingleShot(True)
        self._demo_timer.timeout.connect(self._demo_roundtrip)

    # ------------------------------------------------------------------ state
    @property
    def state(self) -> AssistantState:
        return self._fsm.state

    @property
    def fsm(self) -> StateMachine:
        return self._fsm

    @property
    def transcript(self) -> str:
        return self._transcript

    @property
    def response(self) -> str:
        return self._response

    def _on_fsm_state_changed(self, new: AssistantState, _old: AssistantState) -> None:
        self.stateChanged.emit(new)

    def set_transcript(self, text: str) -> None:
        if self._transcript == text:
            return
        # Check for a language-switch voice command first.
        lang_code = self.parse_voice_command(text)
        if lang_code is not None:
            self._transcript = text
            self.transcriptChanged.emit(text)
            self.language_change_requested.emit(lang_code)
            return
        self._transcript = text
        self.transcriptChanged.emit(text)

    def set_response(self, text: str) -> None:
        if self._response == text:
            return
        self._response = text
        self.responseChanged.emit(text)

    def set_language(self, code: str) -> None:
        """Set the assistant language and notify listeners."""
        self._settings.set_language(code)
        self._settings.sync()
        self.language_change_requested.emit(code)

    def parse_voice_command(self, text: str) -> str | None:
        """Check a transcript for a language-switch voice command.

        Returns the language code if a match is found, otherwise None.
        Patterns like "Eman, Urdu mein baat karo" are recognised.
        """
        lowered = text.strip().lower()
        # Strip optional wake-word prefix.
        for prefix in ("eman,", "eman ", "eman"):
            if lowered.startswith(prefix):
                lowered = lowered[len(prefix):].strip()
                break
        for pattern, code in self._LANG_PATTERNS.items():
            if pattern in lowered:
                return code
        return None

    # ------------------------------------------------------------------ public API
    @Slot()
    def start_listening(self) -> None:
        self._fsm.start_listening()
        self.set_transcript("")
        self.set_response("")

    @Slot()
    def stop_listening(self) -> None:
        self._fsm.stop_listening()

    @Slot()
    def begin_thinking(self) -> None:
        self._fsm.begin_thinking()

    @Slot()
    def start_speaking(self) -> None:
        self._fsm.start_speaking()

    @Slot()
    def finish_speaking(self) -> None:
        self._fsm.finish_speaking()

    @Slot(str)
    def send_text(self, text: str) -> None:
        """Submit a typed message (stub: simulated thinking + response)."""
        text = text.strip()
        if not text:
            return
        self._fsm.begin_thinking()
        self.set_transcript(text)
        self.set_response("")
        self._demo_timer.start(1200)

    @Slot()
    def trigger_error(self, message: str = "Assistant backend unavailable") -> None:
        self._fsm.set_error(message)

    @Slot()
    def recover(self) -> None:
        self._fsm.recover()

    # ------------------------------------------------------------------ demo stub
    def _demo_roundtrip(self) -> None:
        self._fsm.start_speaking()
        demo_replies = {
            "hello": "Hello! Eman is online. How can I help you?",
            "hi": "Hi there. What's on your mind?",
            "eman": "I'm listening. Speak or type your command.",
        }
        key = self._transcript.strip().lower()
        reply = demo_replies.get(
            key, "I've received your message. Voice and LLM backends are wired in the next layer."
        )
        self.set_response(reply)
        QTimer.singleShot(1800, lambda: self._fsm.finish_speaking())
