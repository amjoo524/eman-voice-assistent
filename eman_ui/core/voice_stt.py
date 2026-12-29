"""Offline-first microphone capture (sounddevice) + transcription (faster-whisper)."""

from __future__ import annotations

import concurrent.futures
import logging
import os
import threading
import time
from collections import deque
from pathlib import Path

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

import numpy as np
from PySide6.QtCore import QObject, Signal

from core.audio_hub import AudioInputHub
from core.strings_en import tr_key

try:
    import psutil
except ImportError:  # pragma: no cover
    psutil = None  # type: ignore[assignment]

try:
    import sounddevice as sd
except ImportError:  # pragma: no cover
    sd = None  # type: ignore[assignment]

try:
    from faster_whisper import WhisperModel
except ImportError:  # pragma: no cover
    WhisperModel = None  # type: ignore[assignment]


_MODEL_LOCK = threading.Lock()
_TRANSCRIBE_LOCK = threading.Lock()
_SHARED_MODEL: object | None = None
_SHARED_MODEL_INFO: tuple[str, str] = ("base", "int8")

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


def _build_stt_logger(log_path: Path | None = None) -> logging.Logger:
    logger = logging.getLogger("eman.voice_stt")
    logger.setLevel(logging.INFO)
    if log_path is not None:
        target = str(log_path.resolve())
        already_attached = False
        for handler in list(logger.handlers):
            if getattr(handler, "_eman_stt_owned", False):
                if getattr(handler, "baseFilename", "") == target:
                    already_attached = True
                else:
                    logger.removeHandler(handler)
                    handler.close()
        if not already_attached:
            try:
                log_path.parent.mkdir(parents=True, exist_ok=True)
                handler = logging.FileHandler(log_path, encoding="utf-8")
                handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] [STT] %(message)s"))
                handler._eman_stt_owned = True  # type: ignore[attr-defined]
                logger.addHandler(handler)
            except OSError:
                pass
    return logger


def _close_stt_log_handlers() -> None:
    logger = logging.getLogger("eman.voice_stt")
    for handler in list(logger.handlers):
        if getattr(handler, "_eman_stt_owned", False):
            logger.removeHandler(handler)
            handler.close()


def select_whisper_model_config(model_size: str | None = None) -> tuple[str, str, int]:
    """Choose Whisper model, compute type, and CPU thread count from config & available RAM."""
    env_model = os.getenv("EMAN_WHISPER_MODEL", "").strip()
    if model_size and model_size.strip():
        chosen = model_size.strip()
    elif env_model:
        chosen = env_model
    else:
        chosen = "base"
        if psutil is not None:
            try:
                avail_mb = psutil.virtual_memory().available / (1024 * 1024)
                if avail_mb >= 1500:
                    chosen = "small"
            except Exception:  # noqa: BLE001
                pass
    compute_type = os.getenv("EMAN_WHISPER_COMPUTE", "int8").strip() or "int8"
    cpu_threads = min(4, os.cpu_count() or 4)
    return chosen, compute_type, cpu_threads


def get_shared_whisper_model(model_size: str | None = None) -> object | None:
    """Return a thread-safe shared faster-whisper WhisperModel instance."""
    global _SHARED_MODEL, _SHARED_MODEL_INFO
    if WhisperModel is None:
        return None
    chosen, compute_type, cpu_threads = select_whisper_model_config(model_size)
    with _MODEL_LOCK:
        if _SHARED_MODEL is None:
            _SHARED_MODEL = WhisperModel(
                chosen,
                device="cpu",
                compute_type=compute_type,
                cpu_threads=cpu_threads,
            )
            _SHARED_MODEL_INFO = (chosen, compute_type)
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
    """Remove DC offset and normalize active speech RMS without over-amplifying silence."""
    if audio.size == 0:
        return audio
    centered = audio.astype(np.float32) - float(np.mean(audio))
    active = centered[np.abs(centered) > 0.005]
    ref = active if active.size >= 160 else centered
    rms = float(np.sqrt(np.mean(np.square(ref))))
    if rms < 1e-4:
        return centered
    gain = min(8.0, 0.09 / rms)
    scaled = centered * gain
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
    PRE_PAD_BLOCKS = 8  # ~512 ms pre-speech padding (prevents clipping first syllable)
    POST_PAD_BLOCKS = 4  # ~256 ms post-speech padding (preserves trailing words)
    SILENCE_HOLD_SEC = 0.9
    MIN_SPEECH_SEC = 0.25
    MAX_RECORD_SEC = 20.0
    TRANSCRIBE_TIMEOUT_SEC = 15.0

    def __init__(
        self,
        model_size: str | None = None,
        audio_hub: AudioInputHub | None = None,
        log_path: Path | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._model_size = model_size
        self._hub = audio_hub or AudioInputHub()
        self._logger = _build_stt_logger(
            log_path if log_path is not None else (Path(__file__).resolve().parent.parent / "logs" / "eman.log")
        )
        self._model: object | None = None
        self._is_listening = False
        self._is_testing = False
        self._muted = False
        self._quiet_on_silence = False
        self._speech_language: str = "en"
        self._noise_threshold: float = 0.015
        self._stop_event = threading.Event()
        self.last_timings: dict[str, object] = {}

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

        record_ms = int((time.monotonic() - start_time) * 1000)

        if not self._is_listening or self._muted:
            return

        self._is_listening = False
        self.mic_level_changed.emit(0.0)
        self.listening_stopped.emit()

        if not chunks or not heard_speech:
            self._logger.info("record_ms=%d audio_sec=0.00 status=no_speech", record_ms)
            if not self._quiet_on_silence:
                self.error_occurred.emit(tr_key("voice.no_speech"))
            return

        raw_audio = np.concatenate(chunks, axis=0)
        audio_sec = float(raw_audio.size) / float(self.SAMPLE_RATE)
        if audio_sec < self.MIN_SPEECH_SEC:
            self._logger.info("record_ms=%d audio_sec=%.2f status=too_short", record_ms, audio_sec)
            if not self._quiet_on_silence:
                self.error_occurred.emit(tr_key("voice.no_speech"))
            return

        self.transcribing_started.emit()
        audio = normalize_audio(raw_audio)
        whisper_lang = whisper_language_for(self._speech_language)
        t_transcribe_start = time.monotonic()
        try:
            model = self._get_model()
            if model is None:
                self.error_occurred.emit(tr_key("voice.stt_missing"))
                return
            timeout_s = float(os.getenv("EMAN_STT_TIMEOUT_S", str(self.TRANSCRIBE_TIMEOUT_SEC)) or self.TRANSCRIBE_TIMEOUT_SEC)
            pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
            try:
                def _run_transcribe() -> tuple[str, str, float]:
                    acquired = _TRANSCRIBE_LOCK.acquire(timeout=max(2.0, timeout_s))
                    if not acquired:
                        raise TimeoutError("STT lock busy")
                    try:
                        segments, info = model.transcribe(
                            audio,
                            language=whisper_lang,
                            beam_size=3,
                            best_of=3,
                            temperature=0.0,
                            condition_on_previous_text=False,
                            initial_prompt=None,
                            vad_filter=True,
                            vad_parameters={
                                "min_silence_duration_ms": 500,
                                "speech_pad_ms": 250,
                                "threshold": 0.45,
                            },
                            no_speech_threshold=0.6,
                            compression_ratio_threshold=2.4,
                            log_prob_threshold=-1.0,
                        )
                        joined = " ".join(seg.text.strip() for seg in segments).strip()
                    finally:
                        _TRANSCRIBE_LOCK.release()
                    det_lang = str(getattr(info, "language", whisper_lang or "unknown") or "unknown")
                    det_prob = float(getattr(info, "language_probability", 0.0) or 0.0)
                    return joined, det_lang, det_prob

                text, det_lang, det_prob = pool.submit(_run_transcribe).result(timeout=max(2.0, timeout_s))
            finally:
                pool.shutdown(wait=False, cancel_futures=True)

            transcribe_ms = int((time.monotonic() - t_transcribe_start) * 1000)
            total_ms = record_ms + transcribe_ms
            model_name, compute_type = _SHARED_MODEL_INFO
            self.last_timings = {
                "record_ms": record_ms,
                "audio_sec": round(audio_sec, 2),
                "transcribe_ms": transcribe_ms,
                "total_ms": total_ms,
                "model": model_name,
                "compute_type": compute_type,
                "language_req": whisper_lang or "auto",
                "language_det": det_lang,
                "language_prob": round(det_prob, 2),
            }
            self._logger.info(
                "record_ms=%d audio_sec=%.2f transcribe_ms=%d total_ms=%d model=%s compute=%s lang_req=%s lang_det=%s prob=%.2f chars=%d",
                record_ms, audio_sec, transcribe_ms, total_ms,
                model_name, compute_type, whisper_lang or "auto", det_lang, det_prob, len(text),
            )
            if not text:
                if not self._quiet_on_silence:
                    self.error_occurred.emit(tr_key("voice.no_speech"))
            else:
                self.transcript_ready.emit(text)
        except (concurrent.futures.TimeoutError, TimeoutError):
            transcribe_ms = int((time.monotonic() - t_transcribe_start) * 1000)
            self._logger.warning("record_ms=%d transcribe_ms=%d error=TimeoutError", record_ms, transcribe_ms)
            self.error_occurred.emit(tr_key("voice.no_speech"))
        except Exception as exc:  # noqa: BLE001
            transcribe_ms = int((time.monotonic() - t_transcribe_start) * 1000)
            self._logger.error("record_ms=%d transcribe_ms=%d error=%s", record_ms, transcribe_ms, type(exc).__name__)
            self.error_occurred.emit(tr_key("voice.stt_missing"))
