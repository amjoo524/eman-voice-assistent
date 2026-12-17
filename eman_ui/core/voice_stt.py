"""Offline-first microphone capture (sounddevice) + transcription (faster-whisper)."""

from __future__ import annotations

import os
import threading
import time
from collections import deque

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

import numpy as np
from PySide6.QtCore import QObject, Signal

from core.audio_hub import AudioInputHub
from core.strings_en import tr_key

try:
    import sounddevice as sd
except ImportError:  # pragma: no cover
    sd = None  # type: ignore[assignment]

try:
    from faster_whisper import WhisperModel
except ImportError:  # pragma: no cover
    WhisperModel = None  # type: ignore[assignment]


_MODEL_LOCK = threading.Lock()
_SHARED_MODEL: object | None = None

_LANG_TO_WHISPER: dict[str, str | None] = {
    "auto": None,
    "en": "en",
    "ur": "ur",
    "hi": "hi",
    "bft": "ur",
    "scl": "ur",
    "bsk": "ur",
    "ur-Latn": "ur",
}


def whisper_language_for(language_code: str | None) -> str | None:
    """Route the selected UI language to faster-whisper (Roman Urdu uses Urdu)."""
    return _LANG_TO_WHISPER.get(language_code or "en", "en")


def get_shared_whisper_model(model_size: str | None = None) -> object | None:
    """Return a thread-safe shared faster-whisper WhisperModel instance."""
    global _SHARED_MODEL
    if WhisperModel is None:
        return None
    chosen = (model_size or os.getenv("EMAN_WHISPER_MODEL", "base")).strip() or "base"
    with _MODEL_LOCK:
        if _SHARED_MODEL is None:
            _SHARED_MODEL = WhisperModel(
                chosen,
                device="cpu",
                compute_type="int8",
            )
        return _SHARED_MODEL


def list_input_devices() -> list[tuple[int, str]]:
    """Return a list of (device_index, device_name) for available microphones."""
    if sd is None:
        return []
    devices: list[tuple[int, str]] = []
    try:
        for idx, info in enumerate(sd.query_devices()):
            if int(info.get("max_input_channels", 0)) > 0:
                devices.append((idx, str(info.get("name", f"Mic {idx}"))))
    except Exception:  # noqa: BLE001
        pass
    return devices


def normalize_audio(audio: np.ndarray) -> np.ndarray:
    """Remove DC offset and RMS-normalize speech so quiet voices transcribe clearly."""
    if audio.size == 0:
        return audio
    centered = audio.astype(np.float32) - float(np.mean(audio))
    rms = float(np.sqrt(np.mean(np.square(centered))))
    if rms < 1e-4:
        return centered
    gain = min(14.0, 0.085 / rms)
    scaled = centered * gain
    # Soft-limit peaks above 0.92 instead of letting a single pop block amplification
    return np.clip(scaled, -0.95, 0.95).astype(np.float32)


class VoiceSTT(QObject):
    """Records 16 kHz mono mic audio with VAD padding, normalization, and offline STT."""

    listening_started = Signal()
    listening_stopped = Signal()
    transcribing_started = Signal()
    mic_level_changed = Signal(float)
    transcript_ready = Signal(str)
    error_occurred = Signal(str)

    SAMPLE_RATE = 16000
    BLOCK_SIZE = 1024  # 64 ms at 16 kHz
    PRE_PAD_BLOCKS = 5  # ~320 ms pre-speech padding
    POST_PAD_BLOCKS = 5  # ~320 ms post-speech padding
    SILENCE_HOLD_SEC = 1.4
    MAX_RECORD_SEC = 15.0

    def __init__(
        self,
        model_size: str | None = None,
        audio_hub: AudioInputHub | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._model_size = model_size
        self._hub = audio_hub or AudioInputHub()
        self._model: object | None = None
        self._is_listening = False
        self._is_testing = False
        self._muted = False
        self._quiet_on_silence = False
        self._speech_language: str = "en"
        self._noise_threshold: float = 0.015
        self._stop_event = threading.Event()

    @property
    def is_available(self) -> bool:
        return sd is not None and WhisperModel is not None

    @property
    def is_listening(self) -> bool:
        return self._is_listening

    @property
    def is_testing(self) -> bool:
        return self._is_testing

    def set_device(self, device_index: int | None) -> None:
        self._hub.set_device(device_index)

    def set_language(self, language_code: str) -> None:
        self._speech_language = language_code or "en"

    def set_noise_threshold(self, threshold: float) -> None:
        self._noise_threshold = max(0.004, min(0.08, float(threshold)))

    def set_muted(self, muted: bool) -> None:
        """Mute recognizer while Eman is speaking so TTS is never transcribed."""
        self._muted = muted
        if muted and self._is_listening:
            self.cancel()

    def toggle_listening(self) -> None:
        """Start listening if idle, or stop & transcribe if already listening."""
        if self._is_listening:
            self.stop_listening()
        else:
            self.start_listening()

    def start_listening(self, quiet_on_silence: bool = False) -> None:
        """Begin recording from the selected microphone on a background thread."""
        if self._muted:
            return
        if not self.is_available:
            self.error_occurred.emit(tr_key("voice.stt_missing"))
            return
        if self._is_listening:
            return

        self.stop_mic_test()
        self._quiet_on_silence = quiet_on_silence
        self._is_listening = True
        self._stop_event.clear()
        self.listening_started.emit()

        thread = threading.Thread(target=self._record_and_transcribe, daemon=True)
        thread.start()

    def stop_listening(self) -> None:
        """Signal the active recording loop to finish and transcribe."""
        if self._is_listening:
            self._stop_event.set()

    def cancel(self) -> None:
        """Abort listening without transcribing."""
        if self._is_listening:
            self._is_listening = False
            self._stop_event.set()
            self.mic_level_changed.emit(0.0)
            self.listening_stopped.emit()

    def start_mic_test(self) -> None:
        """Stream live input levels for Settings > Voice without running STT."""
        if not self._hub.is_available or self._is_testing or self._is_listening:
            return
        self._is_testing = True

        def _cb(_mono: np.ndarray, rms: float) -> None:
            if self._is_testing:
                self.mic_level_changed.emit(max(0.0, min(1.0, rms * 14.0)))

        if not self._hub.subscribe("mic_test", _cb):
            self._is_testing = False
            self.error_occurred.emit(tr_key("voice.mic_error"))

    def stop_mic_test(self) -> None:
        """Stop the live microphone level test."""
        if self._is_testing:
            self._is_testing = False
            self._hub.unsubscribe("mic_test")
            self.mic_level_changed.emit(0.0)

    def _get_model(self) -> object:
        if self._model is None:
            self._model = get_shared_whisper_model(self._model_size)
        return self._model

    def _record_and_transcribe(self) -> None:
        pre_roll: deque[np.ndarray] = deque(maxlen=self.PRE_PAD_BLOCKS)
        chunks: list[np.ndarray] = []
        heard_speech = False
        post_blocks_left = 0
        last_voice_time = time.monotonic()
        start_time = last_voice_time

        def _callback(mono: np.ndarray, rms: float) -> None:
            nonlocal heard_speech, last_voice_time, post_blocks_left
            if not self._is_listening or self._muted or self._stop_event.is_set():
                return
            norm_level = max(0.08, min(1.0, rms * 14.0))
            self.mic_level_changed.emit(norm_level)

            now = time.monotonic()
            if not heard_speech:
                pre_roll.append(mono)
                if rms >= self._noise_threshold:
                    heard_speech = True
                    last_voice_time = now
                    chunks.extend(pre_roll)
            else:
                chunks.append(mono)
                if rms >= self._noise_threshold:
                    last_voice_time = now
                    post_blocks_left = self.POST_PAD_BLOCKS
                elif (now - last_voice_time) >= self.SILENCE_HOLD_SEC:
                    if post_blocks_left > 0:
                        post_blocks_left -= 1
                    else:
                        self._stop_event.set()

        if not self._hub.subscribe("voice_stt", _callback):
            self._is_listening = False
            self.mic_level_changed.emit(0.0)
            self.listening_stopped.emit()
            self.error_occurred.emit(tr_key("voice.mic_error"))
            return

        try:
            max_wait = 6.0 if self._quiet_on_silence else self.MAX_RECORD_SEC
            while not self._stop_event.is_set():
                if not heard_speech and (time.monotonic() - start_time) >= max_wait:
                    break
                if (time.monotonic() - start_time) >= self.MAX_RECORD_SEC:
                    break
                time.sleep(0.05)
        finally:
            self._hub.unsubscribe("voice_stt")

        if not self._is_listening or self._muted:
            return

        self._is_listening = False
        self.mic_level_changed.emit(0.0)
        self.listening_stopped.emit()

        if not chunks or not heard_speech:
            if not self._quiet_on_silence:
                self.error_occurred.emit(tr_key("voice.no_speech"))
            return

        self.transcribing_started.emit()
        audio = normalize_audio(np.concatenate(chunks, axis=0))
        whisper_lang = whisper_language_for(self._speech_language)
        prompt = "Eman, open, play, volume, weather." if whisper_lang == "en" else None
        try:
            model = self._get_model()
            segments, _info = model.transcribe(
                audio,
                language=whisper_lang,
                beam_size=3,
                condition_on_previous_text=False,
                initial_prompt=prompt,
                vad_filter=True,
            )
            text = " ".join(seg.text.strip() for seg in segments).strip()
            if not text:
                if not self._quiet_on_silence:
                    self.error_occurred.emit(tr_key("voice.no_speech"))
            else:
                self.transcript_ready.emit(text)
        except Exception:  # noqa: BLE001
            self.error_occurred.emit(tr_key("voice.stt_missing"))
