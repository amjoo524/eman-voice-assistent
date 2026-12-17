"""Stubbed voice, AI, and system backend emitting Qt signals."""

from __future__ import annotations

import math

from PySide6.QtCore import QObject, QTimer, Signal

from core.state_machine import AssistantState, StateMachine


class MockBackend(QObject):
    """Simulates speech recognition, LLM responses, and audio levels."""

    mic_level_changed = Signal(float)
    audio_level_changed = Signal(float)
    message_received = Signal(str, str, str, bool)  # sender, text, lang, is_online
    confirm_requested = Signal(str)  # action description

    _CANNED_REPLIES: dict[str, str] = {
        "play a song": "Playing your favorite offline ambient track now.",
        "check project progress": "The project is 70% complete.",
        "lower the volume": "Volume lowered to 35%.",
        "show today's tasks": "You have 3 tasks today: UI review, particle tuning, and notes sync.",
    }

    def __init__(self, state_machine: StateMachine, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._sm = state_machine
        self._phase = 0.0

        self._level_timer = QTimer(self)
        self._level_timer.setInterval(40)
        self._level_timer.timeout.connect(self._tick_levels)
        self._level_timer.start()

        self._think_timer = QTimer(self)
        self._think_timer.setSingleShot(True)
        self._think_timer.timeout.connect(self._finish_thinking)

        self._speak_timer = QTimer(self)
        self._speak_timer.setSingleShot(True)
        self._speak_timer.timeout.connect(self._finish_speaking)

        self._pending_reply = ""
        self._pending_lang = "English"
        self._pending_online = False

    def toggle_mic(self) -> None:
        """Toggle between READY and LISTENING."""
        if self._sm.state == AssistantState.LISTENING:
            self._sm.transition_to(AssistantState.READY)
        else:
            self._sm.transition_to(AssistantState.LISTENING, force=True)

    def power_reset(self) -> None:
        """Stop active voice/AI work and return to READY."""
        self._think_timer.stop()
        self._speak_timer.stop()
        self._sm.transition_to(AssistantState.READY, force=True)

    def send_user_text(self, text: str, language: str, is_online: bool) -> None:
        """Handle user text or suggestion as if spoken."""
        clean = text.strip()
        if not clean:
            return

        self.message_received.emit("user", clean, language, is_online)
        self._pending_lang = language
        self._pending_online = is_online

        lower = clean.lower()
        self._pending_reply = self._CANNED_REPLIES.get(
            lower,
            f"Got it. I processed \"{clean}\" locally."
            if not is_online
            else f"Got it. Here is my response to \"{clean}\".",
        )

        self._sm.transition_to(AssistantState.THINKING, force=True)
        self._think_timer.start(850)

    def replay_message(self, _text: str) -> None:
        """Simulate replaying an Eman message via TTS."""
        self._sm.transition_to(AssistantState.SPEAKING, force=True)
        self._speak_timer.start(1600)

    def trigger_confirm_demo(self, action_text: str) -> None:
        """Emit a confirmation request (used by F6 demo shortcut)."""
        self.confirm_requested.emit(action_text)

    def _finish_thinking(self) -> None:
        self.message_received.emit(
            "eman", self._pending_reply, self._pending_lang, self._pending_online
        )
        self._sm.transition_to(AssistantState.SPEAKING, force=True)
        self._speak_timer.start(1800)

    def _finish_speaking(self) -> None:
        self._sm.transition_to(AssistantState.READY, force=True)

    def _tick_levels(self) -> None:
        self._phase += 0.09
        if self._sm.state == AssistantState.LISTENING:
            lvl = 0.45 + 0.40 * math.sin(self._phase * 2.1)
            self.mic_level_changed.emit(lvl)
        elif self._sm.state == AssistantState.SPEAKING:
            lvl = 0.50 + 0.42 * math.sin(self._phase * 3.0)
            self.audio_level_changed.emit(lvl)
        else:
            self.mic_level_changed.emit(0.15)
            self.audio_level_changed.emit(0.15)
