"""Offline Windows SAPI5 text-to-speech engine using pyttsx3."""

from __future__ import annotations

import math
import threading

from PySide6.QtCore import QObject, QTimer, Signal

try:
    import pyttsx3
except ImportError:  # pragma: no cover
    pyttsx3 = None  # type: ignore[assignment]


class VoiceTTS(QObject):
    """Non-blocking offline TTS speaker that drives SPEAKING state and audio levels."""

    speaking_started = Signal()
    speaking_finished = Signal()
    audio_level_changed = Signal(float)
    error_occurred = Signal(str)
    _worker_done = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._lock = threading.Lock()
        self._engine: object | None = None
        self._is_speaking = False
        self._phase = 0.0

        self._level_timer = QTimer(self)
        self._level_timer.setInterval(40)
        self._level_timer.timeout.connect(self._tick_level)
        self._worker_done.connect(self._on_worker_done)

    @property
    def is_available(self) -> bool:
        """Return True if pyttsx3 is installed."""
        return pyttsx3 is not None

    @property
    def is_speaking(self) -> bool:
        return self._is_speaking

    def speak(self, text: str) -> bool:
        """Speak text asynchronously on a worker thread. Returns False if unavailable."""
        clean = text.strip()
        if not clean or pyttsx3 is None:
            return False

        self.stop()
        self._is_speaking = True
        self._phase = 0.0
        self._level_timer.start()
        self.speaking_started.emit()

        thread = threading.Thread(target=self._run_tts, args=(clean,), daemon=True)
        thread.start()
        return True

    def stop(self) -> None:
        """Stop any ongoing speech immediately."""
        self._is_speaking = False
        self._level_timer.stop()
        self.audio_level_changed.emit(0.15)
        with self._lock:
            if self._engine is not None:
                try:
                    self._engine.stop()
                except Exception:  # noqa: BLE001
                    pass

    @staticmethod
    def _select_female_voice(engine: object) -> None:
        """Pick an installed female Windows SAPI5 voice if available."""
        try:
            voices = engine.getProperty("voices") or []
        except Exception:  # noqa: BLE001
            return

        female_hints = ("zira", "hazel", "eva", "heera", "aria", "jenny", "female", "woman")
        for voice in voices:
            gender = str(getattr(voice, "gender", "") or "").lower()
            name = str(getattr(voice, "name", "") or "").lower()
            vid = str(getattr(voice, "id", "") or "").lower()
            if "female" in gender or any(h in name or h in vid for h in female_hints):
                engine.setProperty("voice", voice.id)
                return

        if len(voices) > 1:
            engine.setProperty("voice", voices[1].id)

    def _run_tts(self, text: str) -> None:
        try:
            with self._lock:
                engine = pyttsx3.init()
                self._select_female_voice(engine)
                engine.setProperty("rate", 172)
                self._engine = engine
            engine.say(text)
            engine.runAndWait()
        except Exception:  # noqa: BLE001
            self.error_occurred.emit("tts_error")
        finally:
            with self._lock:
                self._engine = None
            if self._is_speaking:
                self._is_speaking = False
                self._worker_done.emit()

    def _on_worker_done(self) -> None:
        self._level_timer.stop()
        self.audio_level_changed.emit(0.15)
        self.speaking_finished.emit()

    def _tick_level(self) -> None:
        if not self._is_speaking:
            return
        self._phase += 0.25
        level = 0.55 + 0.35 * abs(math.sin(self._phase))
        self.audio_level_changed.emit(level)
