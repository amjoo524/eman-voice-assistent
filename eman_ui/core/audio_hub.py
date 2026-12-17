"""Single shared 16 kHz mono microphone stream for STT, wake word, and mic testing."""

from __future__ import annotations

import threading
from typing import Callable

import numpy as np

try:
    import sounddevice as sd
except ImportError:  # pragma: no cover
    sd = None  # type: ignore[assignment]

AudioConsumer = Callable[[np.ndarray, float], None]


class AudioInputHub:
    """Manages ONE shared sounddevice.InputStream across all audio consumers."""

    SAMPLE_RATE = 16000
    BLOCK_SIZE = 1024  # 64 ms

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._consumers: dict[str, AudioConsumer] = {}
        self._stream: object | None = None
        self._device_index: int | None = None

    @property
    def is_available(self) -> bool:
        return sd is not None

    def set_device(self, device_index: int | None) -> None:
        """Switch microphone device, restarting the shared stream if currently active."""
        with self._lock:
            if device_index == self._device_index:
                return
            self._device_index = device_index
            if self._stream is not None:
                self._stop_stream_locked()
                if self._consumers:
                    self._start_stream_locked()

    def subscribe(self, name: str, callback: AudioConsumer) -> bool:
        """Register an audio consumer and start the shared stream if not running."""
        if sd is None:
            return False
        with self._lock:
            self._consumers[name] = callback
            if self._stream is None:
                return self._start_stream_locked()
            return True

    def unsubscribe(self, name: str) -> None:
        """Remove an audio consumer and close the shared stream when none remain."""
        with self._lock:
            self._consumers.pop(name, None)
            if not self._consumers and self._stream is not None:
                self._stop_stream_locked()

    def close(self) -> None:
        """Force-close the shared stream and clear all consumers."""
        with self._lock:
            self._consumers.clear()
            if self._stream is not None:
                self._stop_stream_locked()

    def _on_audio(self, indata: np.ndarray, _frames: int, _t: object, _status: object) -> None:
        mono = indata[:, 0].copy()
        rms = float(np.sqrt(np.mean(np.square(mono))))
        with self._lock:
            targets = list(self._consumers.values())
        for cb in targets:
            try:
                cb(mono, rms)
            except Exception:  # noqa: BLE001
                pass

    def _start_stream_locked(self) -> bool:
        try:
            stream = sd.InputStream(
                device=self._device_index,
                samplerate=self.SAMPLE_RATE,
                channels=1,
                dtype="float32",
                blocksize=self.BLOCK_SIZE,
                callback=self._on_audio,
            )
            stream.start()
            self._stream = stream
            return True
        except Exception:  # noqa: BLE001
            self._stream = None
            return False

    def _stop_stream_locked(self) -> None:
        stream = self._stream
        self._stream = None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:  # noqa: BLE001
                pass
