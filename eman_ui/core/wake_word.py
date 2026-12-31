"""Hands-free local WakeWordService using the shared AudioInputHub."""

from __future__ import annotations

import difflib
import logging
import re
import threading
import time
from collections import deque

import numpy as np
from PySide6.QtCore import QObject, Signal

from core.audio_hub import AudioInputHub
from core.voice_stt import _TRANSCRIBE_LOCK, get_shared_whisper_model, normalize_audio

try:
    import sounddevice as sd
except ImportError:  # pragma: no cover
    sd = None  # type: ignore[assignment]

_WAKE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"^\s*(?:hey|hi|ok|okay|aye|oi|say)?[\s,]*\b(?:eman|eeman|emman|emaan|iman|imaan|aman|amen|emon|imon|ayeman|aiman|ayman|ایمان)\b[\s,.:!?]*",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:eman|eeman|emman|emaan|iman|imaan|aman|amen|emon|imon|ayeman|aiman|ayman|ایمان)\b[\s,.:!?]*",
        re.IGNORECASE,
    ),
    re.compile(r"^\s*(?:e[\s-]+man|he[\s-]+man)\b[\s,.:!?]*", re.IGNORECASE),
)

_WAKE_TARGETS = (
    "eman",
    "iman",
    "aman",
    "amen",
    "emon",
    "imon",
    "eeman",
    "emman",
    "emaan",
    "imaan",
    "aiman",
    "ayman",
)


def play_wake_chime() -> None:
    """Play a short, gentle two-tone chime without blocking the UI thread."""
    def _play() -> None:
        if sd is not None:
            try:
                sr = 16000
                t1 = np.linspace(0, 0.08, int(sr * 0.08), endpoint=False)
                t2 = np.linspace(0, 0.10, int(sr * 0.10), endpoint=False)
                tone = np.concatenate([
                    0.18 * np.sin(2 * np.pi * 880 * t1) * np.hanning(len(t1)),
                    0.18 * np.sin(2 * np.pi * 1175 * t2) * np.hanning(len(t2)),
                ]).astype(np.float32)
                sd.play(tone, samplerate=sr, blocking=False)
                return
            except Exception:  # noqa: BLE001
                pass
        try:
            import winsound

            winsound.Beep(880, 75)
            winsound.Beep(1175, 95)
        except Exception:  # noqa: BLE001
            pass

    threading.Thread(target=_play, daemon=True).start()


def parse_wake_phrase(text: str, min_ratio: float = 0.72) -> tuple[bool, str, float]:
    """Return (matched_wake, remaining_command, best_score) for a transcribed phrase."""
    clean = text.strip()
    if not clean:
        return False, "", 0.0

    for pat in _WAKE_PATTERNS:
        m = pat.search(clean)
        if m:
            remainder = clean[m.end() :].strip(" ,.!?;:")
            return True, remainder, 1.0

    # Fuzzy word-level fallback for "Eman / Iman / Aiman"
    words = re.findall(r"[a-zA-Z]+", clean.lower())
    best_score = 0.0
    best_idx = -1
    for i, w in enumerate(words):
        for target in _WAKE_TARGETS:
            ratio = difflib.SequenceMatcher(None, w, target).ratio()
            if ratio > best_score:
                best_score = ratio
                best_idx = i

    if best_score >= min_ratio and best_idx >= 0:
        remainder_words = words[best_idx + 1 :]
        return True, " ".join(remainder_words), best_score

    return False, "", best_score


class WakeWordService(QObject):
    """Low-CPU local wake-word service sharing ONE AudioInputHub stream."""

    wake_detected = Signal()
    command_detected = Signal(str)
    score_updated = Signal(float)

    SAMPLE_RATE = 16000
    PRE_PAD_BLOCKS = 6  # ~384 ms
    SILENCE_HOLD_SEC = 0.55
    MAX_UTTERANCE_SEC = 3.2
    COOLDOWN_SEC = 2.0

    def __init__(
        self,
        model_size: str | None = None,
        audio_hub: AudioInputHub | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._model_size = model_size
        self._hub = audio_hub or AudioInputHub()
        self._running = False
        self._paused = False
        self._sensitivity = 0.65
        self._last_wake_time = 0.0
        self._thread: threading.Thread | None = None

        self._utterance_lock = threading.Lock()
        self._utterance_ready = threading.Event()
        self._pending_audio: np.ndarray | None = None
        self._pending_queued_at: float = 0.0
        self.last_timings: dict[str, object] = {}

        self._pre_roll: deque[np.ndarray] = deque(maxlen=self.PRE_PAD_BLOCKS)
        self._chunks: list[np.ndarray] = []
        self._heard_speech = False
        self._speech_start = 0.0
        self._last_voice = 0.0

    @property
    def is_available(self) -> bool:
        return self._hub.is_available and get_shared_whisper_model is not None

    def set_sensitivity(self, sensitivity: float) -> None:
        self._sensitivity = max(0.1, min(1.0, float(sensitivity)))

    def _speech_threshold(self) -> float:
        # Higher sensitivity -> lower RMS gate (0.028 down to 0.008)
        return 0.030 - 0.022 * self._sensitivity

    def _fuzzy_threshold(self) -> float:
        # Higher sensitivity -> slightly more permissive fuzzy score (0.84 down to 0.66)
        return 0.86 - 0.20 * self._sensitivity

    def start(self) -> None:
        """Start background wake-word monitoring on the shared mic stream."""
        if not self.is_available or self._running:
            return
        self._running = True
        if not self._paused:
            self._hub.subscribe("wake_word", self._on_audio_chunk)
        self._thread = threading.Thread(target=self._worker_loop, daemon=True)
        self._thread.start()

    def set_paused(self, paused: bool) -> None:
        """Pause/resume wake-word capture cleanly without leaving a second stream."""
        if self._paused == paused:
            return
        self._paused = paused
        self._reset_capture()
        if not self._running:
            return
        if paused:
            self._hub.unsubscribe("wake_word")
        else:
            self._hub.subscribe("wake_word", self._on_audio_chunk)

    def stop(self) -> None:
        """Stop the wake-word thread and unsubscribe from the shared stream."""
        self._running = False
        self._hub.unsubscribe("wake_word")
        self._utterance_ready.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        self._thread = None

    def _reset_capture(self) -> None:
        self._pre_roll.clear()
        self._chunks.clear()
        self._heard_speech = False

    def _on_audio_chunk(self, mono: np.ndarray, rms: float) -> None:
        if not self._running or self._paused:
            return
        now = time.monotonic()
        thresh = self._speech_threshold()

        if not self._heard_speech:
            self._pre_roll.append(mono)
            if rms >= thresh:
                self._heard_speech = True
                self._speech_start = now
                self._last_voice = now
                self._chunks = list(self._pre_roll)
        else:
            self._chunks.append(mono)
            if rms >= thresh:
                self._last_voice = now
            finalize = (
                (now - self._last_voice) >= self.SILENCE_HOLD_SEC
                or (now - self._speech_start) >= self.MAX_UTTERANCE_SEC
            )
            if finalize:
                if len(self._chunks) >= 3:
                    audio = np.concatenate(self._chunks, axis=0)
                    with self._utterance_lock:
                        self._pending_audio = audio
                        self._pending_queued_at = now
                    self._utterance_ready.set()
                self._reset_capture()

    def _worker_loop(self) -> None:
        while self._running:
            self._utterance_ready.wait(timeout=0.3)
            self._utterance_ready.clear()
            if not self._running or self._paused:
                continue

            with self._utterance_lock:
                raw_audio = self._pending_audio
                queued_at = self._pending_queued_at
                self._pending_audio = None
            if raw_audio is None or raw_audio.size < int(self.SAMPLE_RATE * 0.25):
                continue

            if (time.monotonic() - self._last_wake_time) < self.COOLDOWN_SEC:
                continue

            model = get_shared_whisper_model(self._model_size)
            if model is None:
                continue

            if not _TRANSCRIBE_LOCK.acquire(blocking=False):
                continue
            t_transcribe = time.monotonic()
            try:
                audio = normalize_audio(raw_audio)
                segments, _info = model.transcribe(
                    audio,
                    beam_size=1,
                    temperature=0.0,
                    vad_filter=True,
                    condition_on_previous_text=False,
                    initial_prompt="Eman, Hey Eman.",
                )
                text = " ".join(seg.text.strip() for seg in segments).strip()
            except Exception:  # noqa: BLE001
                continue
            finally:
                _TRANSCRIBE_LOCK.release()

            now = time.monotonic()
            transcribe_ms = int((now - t_transcribe) * 1000)
            detect_ms = int((now - queued_at) * 1000) if queued_at > 0 else transcribe_ms

            if not text or not self._running or self._paused:
                continue

            matched, remainder, score = parse_wake_phrase(text, min_ratio=self._fuzzy_threshold())
            self.last_timings = {
                "wake_detect_ms": detect_ms,
                "transcribe_ms": transcribe_ms,
                "matched": matched,
                "score": round(score, 2),
            }
            logging.getLogger("eman.wake_word").info(
                "wake_detect_ms=%d transcribe_ms=%d matched=%s score=%.2f",
                detect_ms,
                transcribe_ms,
                matched,
                score,
            )
            self.score_updated.emit(score)

            if matched and (time.monotonic() - self._last_wake_time) >= self.COOLDOWN_SEC:
                self._last_wake_time = time.monotonic()
                play_wake_chime()
                if len(remainder) >= 2:
                    self.command_detected.emit(remainder)
                else:
                    self.wake_detected.emit()


WakeWordListener = WakeWordService
