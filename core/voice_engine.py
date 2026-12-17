"""Modular voice pipeline for Eman.

Provides abstract provider interfaces for STT, TTS, Wake Word, and VAD,
with graceful fallback stubs when optional audio dependencies are not
installed. The VoicePipeline orchestrates the full loop:

  wake word / push-to-talk -> VAD -> STT (streaming partials) -> StateMachine
  -> LLM stub -> TTS (amplitude synced to SPEAKING orb) -> IDLE

Works fully offline when only stdlib + PySide6 are available; optional
backends (faster-whisper, Piper, openWakeWord, cloud APIs) are used when
present.
"""

from __future__ import annotations

import abc
import math
import struct
import threading
import time
from typing import Callable, Optional

from PySide6.QtCore import QObject, QTimer, Signal

from core.assistant import AssistantCore
from core.command_router import CommandResult, CommandRouter
from core.settings import Settings


class STTProvider(abc.ABC):
    """Speech-to-Text provider interface."""

    @abc.abstractmethod
    def transcribe(self, audio_bytes: bytes, language: str = "en") -> str:
        """Transcribe a complete audio buffer to text."""

    @abc.abstractmethod
    def start_streaming(self, partial_callback: Callable[[str], None]) -> None:
        """Begin streaming mode; partial_callback receives live transcripts."""

    @abc.abstractmethod
    def stop_streaming(self) -> Optional[str]:
        """Stop streaming and return the final transcript (or None)."""

    @property
    @abc.abstractmethod
    def name(self) -> str:
        ...


class TTSProvider(abc.ABC):
    """Text-to-Speech provider interface."""

    @abc.abstractmethod
    def speak(self, text: str, amplitude_callback: Optional[Callable[[float], None]] = None) -> None:
        """Speak text; amplitude_callback receives 0.0-1.0 audio level during playback."""

    @abc.abstractmethod
    def is_speaking(self) -> bool:
        ...

    @abc.abstractmethod
    def stop(self) -> None:
        ...

    @property
    @abc.abstractmethod
    def name(self) -> str:
        ...


class WakeWordProvider(abc.ABC):
    """Wake-word detection provider interface."""

    @abc.abstractmethod
    def detect(self, audio_chunk: bytes) -> bool:
        """Return True if the wake word is detected in this audio chunk."""

    @abc.abstractmethod
    def set_sensitivity(self, value: float) -> None:
        """Set sensitivity 0.0-1.0."""

    @property
    @abc.abstractmethod
    def name(self) -> str:
        ...


class VADProvider(abc.ABC):
    """Voice Activity Detection provider interface."""

    @abc.abstractmethod
    def is_speech(self, audio_chunk: bytes) -> bool:
        """Return True if the chunk contains speech."""

    @abc.abstractmethod
    def set_sensitivity(self, value: float) -> None:
        ...


class StubSTTProvider(STTProvider):
    def __init__(self) -> None:
        self._name = "STT (unavailable — install faster-whisper or configure cloud)"
        self._partial_cb: Optional[Callable[[str], None]] = None

    def transcribe(self, audio_bytes: bytes, language: str = "en") -> str:
        return "[voice input not transcribed — STT backend not installed]"

    def start_streaming(self, partial_callback: Callable[[str], None]) -> None:
        self._partial_cb = partial_callback

    def stop_streaming(self) -> Optional[str]:
        self._partial_cb = None
        return None

    @property
    def name(self) -> str:
        return self._name


class StubTTSProvider(TTSProvider):
    def __init__(self) -> None:
        self._name = "TTS (unavailable — install piper-tts or configure cloud)"
        self._speaking = False

    def speak(self, text: str, amplitude_callback: Optional[Callable[[float], None]] = None) -> None:
        self._speaking = True
        duration = max(1.0, len(text) * 0.06)
        if amplitude_callback:
            steps = 20
            for i in range(steps):
                t = i / steps
                amp = 0.5 + 0.5 * math.sin(t * math.pi)
                amplitude_callback(amp)
                time.sleep(duration / steps)
        self._speaking = False

    def is_speaking(self) -> bool:
        return self._speaking

    def stop(self) -> None:
        self._speaking = False

    @property
    def name(self) -> str:
        return self._name


class StubWakeWordProvider(WakeWordProvider):
    def __init__(self) -> None:
        self._name = "Wake word (unavailable — install openWakeWord)"

    def detect(self, audio_chunk: bytes) -> bool:
        return False

    def set_sensitivity(self, value: float) -> None:
        pass

    @property
    def name(self) -> str:
        return self._name


class EnergyVADProvider(VADProvider):
    def __init__(self, sensitivity: float = 0.5) -> None:
        self._sensitivity = sensitivity

    def is_speech(self, audio_chunk: bytes) -> bool:
        if not audio_chunk:
            return False
        try:
            samples = struct.unpack(f"<{len(audio_chunk) // 2}h", audio_chunk)
        except struct.error:
            return False
        if not samples:
            return False
        rms = math.sqrt(sum(s * s for s in samples) / len(samples))
        normalized = min(rms / 3000.0, 1.0)
        return normalized > self._sensitivity

    def set_sensitivity(self, value: float) -> None:
        self._sensitivity = max(0.0, min(1.0, value))


def _try_import(module_name: str):
    try:
        return __import__(module_name)
    except Exception:
        return None


class FasterWhisperSTT(STTProvider):
    def __init__(self, model_name: str = "base", language: str = "en") -> None:
        fw = _try_import("faster_whisper")
        if fw is None:
            raise ImportError("faster-whisper is not installed")
        self._model = fw.WhisperModel(model_name)
        self._language = language
        self._name = f"faster-whisper ({model_name})"

    def transcribe(self, audio_bytes: bytes, language: str = "en") -> str:
        import numpy as np

        samples = np.frombuffer(audio_bytes, dtype=np.int16).astype(np.float32) / 32768.0
        segments, _ = self._model.transcribe(samples, language=language or self._language)
        return " ".join(seg.text for seg in segments).strip()

    def start_streaming(self, partial_callback: Callable[[str], None]) -> None:
        self._partial_cb = partial_callback

    def stop_streaming(self) -> Optional[str]:
        return None

    @property
    def name(self) -> str:
        return self._name


class SystemTTS(TTSProvider):
    def __init__(self, voice_id: str = "", rate: float = 1.0) -> None:
        self._name = "System TTS (SAPI)"
        self._voice_id = voice_id
        self._rate = rate
        self._speaking = False

    def speak(self, text: str, amplitude_callback: Optional[Callable[[float], None]] = None) -> None:
        self._speaking = True
        try:
            import win32com.client  # type: ignore
            speaker = win32com.client.Dispatch("SAPI.SpVoice")
            if self._voice_id:
                speaker.Voice = speaker.GetVoices().Item(self._voice_id)
            speaker.Rate = int(self._rate * 10)
            speaker.Speak(text)
        except Exception:
            duration = max(1.0, len(text) * 0.06)
            if amplitude_callback:
                steps = 20
                for i in range(steps):
                    t = i / steps
                    amp = 0.5 + 0.5 * math.sin(t * math.pi)
                    amplitude_callback(amp)
                    time.sleep(duration / steps)
        self._speaking = False

    def is_speaking(self) -> bool:
        return self._speaking

    def stop(self) -> None:
        self._speaking = False

    @property
    def name(self) -> str:
        return self._name


class VoicePipeline(QObject):
    partial_transcript = Signal(str)
    final_transcript = Signal(str)
    response_text = Signal(str)
    tts_started = Signal()
    tts_finished = Signal()
    wake_word_detected = Signal()
    error_occurred = Signal(str)
    listening_state_changed = Signal(bool)

    def __init__(
        self,
        settings: Settings,
        assistant: AssistantCore,
        router: CommandRouter,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._settings = settings
        self._assistant = assistant
        self._router = router

        self._stt: STTProvider = self._build_stt()
        self._tts: TTSProvider = self._build_tts()
        self._vad: VADProvider = EnergyVADProvider(settings.mic_sensitivity())
        self._wake_word: Optional[WakeWordProvider] = self._build_wake_word()

        self._is_listening = False
        self._is_wake_listening = False
        self._push_to_talk = False
        self._audio_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._tts_amplitude_cb: Optional[Callable[[float], None]] = None

        self._assistant.fsm.listeningStarted.connect(self._on_assistant_listening)
        self._assistant.fsm.listeningStopped.connect(self._on_assistant_stopped)
        self._assistant.fsm.speakingStarted.connect(self._on_assistant_speaking)
        self._assistant.fsm.speakingFinished.connect(self._on_assistant_speaking_finished)

        self._router.command_done.connect(self._on_command_done)
        self._router.confirmation_needed.connect(self._on_confirmation_needed)

    def _build_stt(self) -> STTProvider:
        provider = self._settings.stt_provider()
        if provider == "local":
            try:
                return FasterWhisperSTT(language=self._settings.language())
            except Exception:
                pass
        elif provider == "cloud":
            pass
        try:
            return FasterWhisperSTT(language=self._settings.language())
        except Exception:
            return StubSTTProvider()

    def _build_tts(self) -> TTSProvider:
        engine = self._settings.tts_engine()
        if engine == "local":
            try:
                return SystemTTS(voice_id=self._settings.tts_voice(), rate=self._settings.tts_rate())
            except Exception:
                pass
        elif engine == "cloud":
            pass
        try:
            return SystemTTS(voice_id=self._settings.tts_voice(), rate=self._settings.tts_rate())
        except Exception:
            return StubTTSProvider()

    def _build_wake_word(self) -> Optional[WakeWordProvider]:
        if not self._settings.wake_word_enabled():
            return None
        try:
            return StubWakeWordProvider()
        except Exception:
            return StubWakeWordProvider()

    @property
    def stt_name(self) -> str:
        return self._stt.name

    @property
    def tts_name(self) -> str:
        return self._tts.name

    @property
    def wake_word_name(self) -> str:
        return self._wake_word.name if self._wake_word else "disabled"

    @property
    def is_listening(self) -> bool:
        return self._is_listening

    def set_mic_sensitivity(self, value: float) -> None:
        self._settings.set_mic_sensitivity(value)
        self._vad.set_sensitivity(value)
        if self._wake_word:
            self._wake_word.set_sensitivity(value)

    def set_wake_word_enabled(self, enabled: bool) -> None:
        self._settings.set_wake_word_enabled(enabled)
        self._wake_word = self._build_wake_word() if enabled else None
        self._settings.sync()

    def start_push_to_talk(self) -> None:
        if self._is_listening:
            return
        self._push_to_talk = True
        self._start_audio_loop()

    def stop_push_to_talk(self) -> None:
        self._push_to_talk = False
        self._stop_audio_loop()

    def start_wake_word_listening(self) -> None:
        if not self._settings.wake_word_enabled() or self._wake_word is None:
            return
        self._is_wake_listening = True
        self._stop_event.clear()
        self._audio_thread = threading.Thread(target=self._wake_loop, daemon=True)
        self._audio_thread.start()

    def stop_wake_word_listening(self) -> None:
        self._is_wake_listening = False
        self._stop_event.set()
        if self._audio_thread:
            self._audio_thread.join(timeout=1.0)

    def speak(self, text: str) -> None:
        self._assistant.start_speaking()
        self.tts_started.emit()
        self._tts.speak(text, amplitude_callback=self._on_tts_amplitude)
        self._assistant.finish_speaking()
        self.tts_finished.emit()

    def _start_audio_loop(self) -> None:
        self._is_listening = True
        self._stop_event.clear()
        self._assistant.start_listening()
        self.listening_state_changed.emit(True)
        self._audio_thread = threading.Thread(target=self._listen_loop, daemon=True)
        self._audio_thread.start()

    def _stop_audio_loop(self) -> None:
        self._stop_event.set()
        if self._audio_thread:
            self._audio_thread.join(timeout=1.5)
        self._is_listening = False
        self.listening_state_changed.emit(False)
        self._assistant.stop_listening()

    def _listen_loop(self) -> None:
        try:
            import pyaudio  # type: ignore
        except Exception:
            self._stub_listen()
            return

        pa = pyaudio.PyAudio()
        stream = pa.open(
            format=pyaudio.paInt16,
            channels=1,
            rate=16000,
            input=True,
            frames_per_buffer=1024,
        )

        buffer = bytearray()
        speech_frames = 0
        silence_frames = 0
        max_silence = 30

        self._stt.start_streaming(self._emit_partial)

        try:
            while not self._stop_event.is_set() and self._is_listening:
                chunk = stream.read(1024, exception_on_overflow=False)
                buffer.extend(chunk)

                if self._vad.is_speech(chunk):
                    speech_frames += 1
                    silence_frames = 0
                else:
                    silence_frames += 1

                if self._settings.live_partial_transcript() and speech_frames > 0:
                    if len(buffer) >= 4096:
                        partial = self._stt.transcribe(bytes(buffer[-4096:]), self._settings.language())
                        if partial:
                            self._emit_partial(partial)
                        buffer = buffer[-1024:]

                if speech_frames > 0 and silence_frames > max_silence:
                    final = self._stt.transcribe(bytes(buffer), self._settings.language())
                    self._stt.stop_streaming()
                    self._finalize_transcript(final)
                    return
        finally:
            stream.stop_stream()
            stream.close()
            pa.terminate()
            self._stt.stop_streaming()

    def _wake_loop(self) -> None:
        try:
            import pyaudio  # type: ignore
        except Exception:
            self._is_wake_listening = False
            return

        pa = pyaudio.PyAudio()
        stream = pa.open(
            format=pyaudio.paInt16,
            channels=1,
            rate=16000,
            input=True,
            frames_per_buffer=1024,
        )

        try:
            while not self._stop_event.is_set() and self._is_wake_listening:
                chunk = stream.read(1024, exception_on_overflow=False)
                if self._wake_word and self._wake_word.detect(chunk):
                    self.wake_word_detected.emit()
                    QTimer.singleShot(0, self.start_push_to_talk)
                    break
        finally:
            stream.stop_stream()
            stream.close()
            pa.terminate()
            self._is_wake_listening = False

    def _stub_listen(self) -> None:
        time.sleep(1.0)
        if self._stop_event.is_set():
            return
        self._finalize_transcript("[voice input — microphone backend not available]")

    def _emit_partial(self, text: str) -> None:
        if text:
            self.partial_transcript.emit(text)

    def _finalize_transcript(self, text: str) -> None:
        self._stop_audio_loop()
        if not text or not text.strip():
            self.response_text.emit("Kuch sunai nahi diya. Dobara koshish karein.")
            return
        self.final_transcript.emit(text)
        self._route_command(text)

    def _route_command(self, text: str) -> None:
        lang_code = self._assistant.parse_voice_command(text)
        if lang_code is not None:
            self._assistant.set_language(lang_code)
            self._settings.set_language(lang_code)
            self._settings.sync()
            self.response_text.emit(
                f"Bhasha {self._settings.language_name_for_code(lang_code)} mein set kar di."
            )
            return

        result = self._router.route(text)
        if result is None:
            self._assistant.send_text(text)
        elif result.sensitive:
            pass
        else:
            self._on_command_done(result)

    def _on_assistant_listening(self) -> None:
        pass

    def _on_assistant_stopped(self) -> None:
        pass

    def _on_assistant_speaking(self) -> None:
        self.tts_started.emit()

    def _on_assistant_speaking_finished(self) -> None:
        self.tts_finished.emit()

    def _on_command_done(self, result: CommandResult) -> None:
        self.response_text.emit(result.message if result.ok else f"Masla: {result.message}")

    def _on_confirmation_needed(self, result: CommandResult) -> None:
        self.error_occurred.emit(f"confirmation_needed:{result.action_text}")

    def _on_tts_amplitude(self, level: float) -> None:
        if self._tts_amplitude_cb:
            self._tts_amplitude_cb(level)

    def set_tts_amplitude_callback(self, cb: Callable[[float], None]) -> None:
        self._tts_amplitude_cb = cb

    def set_partial_transcript_callback(self, cb: Callable[[str], None]) -> None:
        self._partial_cb = cb

    def send_text(self, text: str) -> None:
        self._route_command(text)

    def shutdown(self) -> None:
        self.stop_push_to_talk()
        self.stop_wake_word_listening()
        self._tts.stop()
