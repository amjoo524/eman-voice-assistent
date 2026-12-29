"""Separate, testable Gemini Live API (v1beta Live Interactions) voice-session adapter."""

from __future__ import annotations

import asyncio
import base64
import os
import queue
import threading
from typing import Any, Callable

import numpy as np
from PySide6.QtCore import QObject, Signal

try:
    from google import genai
except ImportError:  # pragma: no cover
    genai = None  # type: ignore[assignment]

try:
    import sounddevice as sd
except ImportError:  # pragma: no cover
    sd = None  # type: ignore[assignment]

LIVE_MODEL_DEFAULT = "gemini-live-1"
INPUT_SAMPLE_RATE = 16000
OUTPUT_SAMPLE_RATE = 24000


def float32_to_pcm16_b64(mono: np.ndarray) -> str:
    """Convert [-1.0, 1.0] float32 mono audio into base64 16-bit little-endian PCM."""
    clipped = np.clip(mono, -1.0, 1.0)
    pcm16 = (clipped * 32767.0).astype("<i2")
    return base64.b64encode(pcm16.tobytes()).decode("ascii")


def pcm16_b64_to_int16(data_b64: str) -> np.ndarray:
    """Decode base64 16-bit little-endian PCM into a 1D int16 numpy array."""
    raw = base64.b64decode(data_b64)
    even = len(raw) - (len(raw) % 2)
    if even <= 0:
        return np.empty(0, dtype=np.int16)
    return np.frombuffer(raw[:even], dtype="<i2").copy()


class LiveVoiceSession(QObject):
    """Non-blocking adapter for Gemini Live Interactions (v1beta WebSocket)."""

    connected = Signal(str)  # interaction_id
    disconnected = Signal()
    transcript_delta = Signal(str, str, bool)  # source ("user"|"model"), text, is_final
    audio_level_changed = Signal(float)
    interrupted = Signal()
    tool_call_requested = Signal(str, str, dict)  # call_id, name, arguments
    reconnection_requested = Signal(str)  # interaction_id
    error_occurred = Signal(str)

    def __init__(
        self,
        api_key: str | None = None,
        model: str = LIVE_MODEL_DEFAULT,
        voice: str = "Fola",
        language: str = "en-US",
        system_instruction: str = "You are Eman, a helpful, concise desktop voice assistant.",
        audio_sink: Callable[[np.ndarray], None] | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._api_key = (api_key if api_key is not None else os.getenv("GEMINI_API_KEY", "")).strip()
        self._model = model
        self._voice = voice
        self._language = language
        self._system_instruction = system_instruction
        self._audio_sink = audio_sink

        self._running = False
        self._thread: threading.Thread | None = None
        self._outgoing: queue.Queue[dict[str, Any] | None] = queue.Queue(maxsize=256)
        self._audio_flush_event = threading.Event()
        self._interaction_id: str = ""

    @property
    def is_available(self) -> bool:
        return genai is not None and bool(self._api_key)

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def interaction_id(self) -> str:
        return self._interaction_id

    def start(self, tools: list[dict[str, Any]] | None = None) -> bool:
        """Start the live WebSocket session on a background thread."""
        if self._running:
            return True
        if not self.is_available:
            self.error_occurred.emit("Gemini Live API requires google-genai and GEMINI_API_KEY.")
            return False
        self._running = True
        self._audio_flush_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop,
            args=(tools or [],),
            daemon=True,
        )
        self._thread.start()
        return True

    def push_audio_frame(self, mono: np.ndarray) -> None:
        """Queue a 16 kHz float32 mono mic frame for streaming to Gemini Live."""
        if not self._running or mono.size == 0:
            return
        payload = {"event_type": "input.audio.append", "data": float32_to_pcm16_b64(mono)}
        try:
            self._outgoing.put_nowait(payload)
        except queue.Full:
            pass

    def send_text_immediate(self, text: str) -> None:
        """Send a text turn with mode='immediate' to interrupt active model speech."""
        clean = text.strip()
        if not self._running or not clean:
            return
        payload = {
            "event_type": "input",
            "content": [{"type": "text", "text": clean}],
            "mode": "immediate",
        }
        try:
            self._outgoing.put_nowait(payload)
        except queue.Full:
            pass

    def send_tool_result(
        self, call_id: str, name: str, result: dict[str, Any] | str, is_error: bool = False
    ) -> None:
        """Send a client function_result event back to the active Live session."""
        if not self._running:
            return
        payload = {
            "event_type": "function_result",
            "call_id": call_id,
            "name": name,
            "is_error": is_error,
            "result": result,
        }
        try:
            self._outgoing.put_nowait(payload)
        except queue.Full:
            pass

    def stop(self) -> None:
        """Gracefully stop the live session and wait briefly for worker cleanup."""
        self._running = False
        self._audio_flush_event.set()
        try:
            self._outgoing.put_nowait(None)
        except queue.Full:
            pass
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        self._thread = None

    def _handle_server_event(self, event: Any, out_stream: Any = None) -> None:
        """Process one server event (supports both dict and SDK attribute objects)."""
        get = (lambda k, d=None: event.get(k, d)) if isinstance(event, dict) else (lambda k, d=None: getattr(event, k, d))
        etype = str(get("event_type", "") or "")

        if etype == "output.interrupted":
            self._audio_flush_event.set()
            self.audio_level_changed.emit(0.15)
            self.interrupted.emit()
            return

        if etype == "output.audio.append":
            if self._audio_flush_event.is_set():
                self._audio_flush_event.clear()
            data_b64 = str(get("data", "") or "")
            if data_b64:
                samples = pcm16_b64_to_int16(data_b64)
                if samples.size > 0:
                    rms = float(np.sqrt(np.mean(np.square(samples.astype(np.float32) / 32768.0))))
                    self.audio_level_changed.emit(max(0.20, min(1.0, rms * 4.5)))
                    if self._audio_sink is not None:
                        self._audio_sink(samples)
                    elif out_stream is not None:
                        out_stream.write(samples.reshape(-1, 1))
            return

        if etype in {"output.transcript.delta", "output.transcript.stop"}:
            source = str(get("source", "model") or "model")
            text = str(get("text", "") or "")
            is_final = etype == "output.transcript.stop" or get("transcription_type") == "final"
            if text or is_final:
                self.transcript_delta.emit(source, text, bool(is_final))
            return

        if etype == "function_call":
            call_id = str(get("call_id", "") or "")
            name = str(get("name", "") or "")
            args = get("arguments", {}) or {}
            if not isinstance(args, dict):
                args = {"raw": args}
            self.tool_call_requested.emit(call_id, name, args)
            return

        if etype == "interaction.requires_reconnection":
            self.reconnection_requested.emit(self._interaction_id)
            return

        if etype == "error":
            err = get("error", {}) or {}
            code = err.get("code", "") if isinstance(err, dict) else getattr(err, "code", "")
            if code in {"rate_limit_exceeded", "quota_exceeded", "too_many_requests"}:
                self.error_occurred.emit(f"Gemini Live quota/rate limit reached ({code}).")
            else:
                self.error_occurred.emit(f"Gemini Live error: {code or 'unknown'}")

    def _run_loop(self, tools: list[dict[str, Any]]) -> None:
        try:
            asyncio.run(self._async_session(tools))
        except Exception as exc:  # noqa: BLE001
            msg = str(exc).replace(self._api_key, "[REDACTED]") if self._api_key else str(exc)
            self.error_occurred.emit(f"Live session ended: {msg}")
        finally:
            self._running = False
            self.audio_level_changed.emit(0.15)
            self.disconnected.emit()

    async def _async_session(self, tools: list[dict[str, Any]]) -> None:
        client = genai.Client(api_key=self._api_key, http_options={"api_version": "v1beta"})
        interaction = client.interactions.create(
            model=self._model,
            store=False,
            system_instruction=self._system_instruction,
            tools=tools or None,
            generation_config={
                "thinking_level": "low",
                "speech_config": [{"voice": self._voice, "language": self._language}],
            },
            api_version="v1beta",
        )
        self._interaction_id = str(getattr(interaction, "id", ""))
        self.connected.emit(self._interaction_id)

        out_stream = (
            sd.OutputStream(samplerate=OUTPUT_SAMPLE_RATE, channels=1, dtype="int16")
            if (sd is not None and self._audio_sink is None)
            else None
        )
        if out_stream is not None:
            out_stream.start()
        try:
            async with client.aio.interactions.connect(
                self._interaction_id, api_version="v1beta"
            ) as session:
                sender_task = asyncio.create_task(self._send_worker(session))
                try:
                    async for event in session.receive():
                        if not self._running:
                            break
                        self._handle_server_event(event, out_stream=out_stream)
                finally:
                    sender_task.cancel()
                    try:
                        await session.complete()
                    except Exception:  # noqa: BLE001
                        pass
        finally:
            if out_stream is not None:
                out_stream.stop()
                out_stream.close()

    async def _send_worker(self, session: Any) -> None:
        loop = asyncio.get_running_loop()
        while self._running:
            item = await loop.run_in_executor(None, self._outgoing.get)
            if item is None:
                break
            await session.send(item)
