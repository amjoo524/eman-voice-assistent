"""Unit tests for the Phase Four Gemini Live API voice-session adapter."""

from __future__ import annotations

import base64
import unittest

import numpy as np
from PySide6.QtWidgets import QApplication

from core.live_session import LiveVoiceSession, float32_to_pcm16_b64, pcm16_b64_to_int16


class LiveVoiceSessionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def test_pcm16_roundtrip_conversion(self) -> None:
        samples = np.array([0.0, 0.5, -0.5, 1.0, -1.0], dtype=np.float32)
        encoded = float32_to_pcm16_b64(samples)
        decoded = pcm16_b64_to_int16(encoded)
        self.assertEqual(decoded.dtype, np.int16)
        self.assertEqual(len(decoded), 5)
        self.assertEqual(int(decoded[0]), 0)
        self.assertGreater(int(decoded[1]), 16000)
        self.assertLess(int(decoded[2]), -16000)

    def test_server_events_audio_interrupt_tool_and_quota_error(self) -> None:
        received_audio: list[np.ndarray] = []
        session = LiveVoiceSession(api_key="test-key", audio_sink=received_audio.append)
        session._running = True

        transcripts: list[tuple[str, str, bool]] = []
        interrupted: list[bool] = []
        tools: list[tuple[str, str, dict]] = []
        errors: list[str] = []

        session.transcript_delta.connect(lambda s, t, f: transcripts.append((s, t, f)))
        session.interrupted.connect(lambda: interrupted.append(True))
        session.tool_call_requested.connect(lambda cid, name, args: tools.append((cid, name, args)))
        session.error_occurred.connect(errors.append)

        # 1. Audio output event
        pcm_b64 = base64.b64encode(np.array([1000, -1000], dtype="<i2").tobytes()).decode("ascii")
        session._handle_server_event({"event_type": "output.audio.append", "data": pcm_b64})
        self.assertEqual(len(received_audio), 1)
        self.assertEqual(received_audio[0].tolist(), [1000, -1000])

        # 2. Transcript delta
        session._handle_server_event({
            "event_type": "output.transcript.delta",
            "source": "model",
            "text": "Hello!",
            "transcription_type": "final",
        })
        self.assertEqual(transcripts, [("model", "Hello!", True)])

        # 3. Interruption / barge-in
        session._handle_server_event({"event_type": "output.interrupted"})
        self.assertEqual(interrupted, [True])

        # 4. Tool call + queued tool result
        session._handle_server_event({
            "event_type": "function_call",
            "call_id": "c1",
            "name": "open_app",
            "arguments": {"target": "notepad"},
        })
        self.assertEqual(tools, [("c1", "open_app", {"target": "notepad"})])
        session.send_tool_result("c1", "open_app", {"ok": True})
        queued = session._outgoing.get_nowait()
        self.assertEqual(queued["event_type"], "function_result")
        self.assertEqual(queued["call_id"], "c1")

        # 5. Quota error
        session._handle_server_event({"event_type": "error", "error": {"code": "quota_exceeded"}})
        self.assertEqual(len(errors), 1)
        self.assertIn("quota_exceeded", errors[0])

        session.stop()
        self.assertFalse(session.is_running)


if __name__ == "__main__":
    unittest.main()
