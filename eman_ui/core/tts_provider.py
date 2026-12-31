"""Abstract TTSProvider interface and NullTTS placeholder."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal


class TTSProvider(QObject):
    """Abstract text-to-speech provider interface."""

    speaking_started = Signal()
    first_audio_played = Signal()
    speaking_finished = Signal()
    audio_level_changed = Signal(float)
    error_occurred = Signal(str)
    usage_updated = Signal(int)
    urdu_fallback_changed = Signal(bool)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)

    @property
    def is_available(self) -> bool:
        return False

    @property
    def is_speaking(self) -> bool:
        return False

    def speak(self, text: str, language: str = "") -> bool:
        """Start speaking text asynchronously. Returns True if playback started."""
        raise NotImplementedError

    def cancel(self) -> None:
        """Immediately stop any active TTS synthesis or audio playback."""
        raise NotImplementedError

    def set_volume(self, volume: float) -> None:
        """Set playback volume in [0.0, 1.0]."""
        _ = volume


class NullTTS(TTSProvider):
    """No-op TTSProvider used when no API key is configured or voice is off."""

    def speak(self, text: str, language: str = "") -> bool:
        _ = (text, language)
        return False

    def cancel(self) -> None:
        return
