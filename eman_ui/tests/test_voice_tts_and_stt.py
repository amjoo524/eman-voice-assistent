"""Unit tests for VoiceTTS (TTSProvider offline fallback) and VoiceSTT transcription timeout."""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
from PySide6.QtWidgets import QApplication

from core.tts_provider import TTSProvider
from core.voice_stt import (
    VoiceSTT,
    _close_stt_log_handlers,
    normalize_audio,
    select_whisper_model_config,
)
from core.voice_tts import VoiceTTS


class VoiceTTSTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def test_voice_tts_implements_tts_provider_and_cancel_emits_finished(self) -> None:
        tts = VoiceTTS()
        self.assertIsInstance(tts, TTSProvider)
        tts.set_volume(0.5)
        self.assertEqual(tts._volume, 0.5)

        finished: list[bool] = []
        tts.speaking_finished.connect(lambda: finished.append(True))
        tts._is_speaking = True
        tts.cancel()

        self.assertFalse(tts.is_speaking)
        self.assertEqual(finished, [True])

    def test_voice_tts_speak_returns_false_when_pyttsx3_missing(self) -> None:
        tts = VoiceTTS()
        with patch("core.voice_tts.pyttsx3", None):
            self.assertFalse(tts.speak("Hello", "English"))


class VoiceSTTTimeoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def test_transcribe_timeout_emits_error_and_stops_cleanly(self) -> None:
        hub = MagicMock()
        hub.is_available = True

        def _subscribe(_name: str, cb) -> bool:
            # Feed one loud chunk so heard_speech becomes True, then let stop_listening end recording.
            cb(np.full(1024, 0.2, dtype=np.float32), 0.2)
            stt.stop_listening()
            return True

        hub.subscribe.side_effect = _subscribe
        stt = VoiceSTT(audio_hub=hub)

        slow_model = MagicMock()
        def _slow_transcribe(*_args, **_kwargs):
            time.sleep(2.5)
            return iter([SimpleNamespace(text="hello")]), None

        slow_model.transcribe.side_effect = _slow_transcribe

        errors: list[str] = []
        stt.error_occurred.connect(errors.append)

        with patch.object(stt, "_get_model", return_value=slow_model), patch.dict(
            os.environ, {"EMAN_STT_TIMEOUT_S": "0.2"}
        ):
            stt._is_listening = True
            stt._stop_event.clear()
            stt._record_and_transcribe()
            self._app.processEvents()

        self.assertFalse(stt.is_listening)
        self.assertEqual(len(errors), 1)


class VoiceSTTAccuracyAndConfigTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def test_select_whisper_model_config_respects_ram_and_env(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            with patch("core.voice_stt.psutil") as mock_psutil:
                mock_psutil.virtual_memory.return_value = SimpleNamespace(available=2000 * 1024 * 1024)
                model, compute, threads = select_whisper_model_config()
                self.assertEqual(model, "small")
                self.assertEqual(compute, "int8")
                self.assertGreaterEqual(threads, 1)

                mock_psutil.virtual_memory.return_value = SimpleNamespace(available=900 * 1024 * 1024)
                model_low, _, _ = select_whisper_model_config()
                self.assertEqual(model_low, "base")

        with patch.dict(os.environ, {"EMAN_WHISPER_MODEL": "base.en", "EMAN_WHISPER_COMPUTE": "float32"}):
            model_env, compute_env, _ = select_whisper_model_config()
            self.assertEqual(model_env, "base.en")
            self.assertEqual(compute_env, "float32")

    def test_normalize_audio_does_not_over_amplify_silence(self) -> None:
        speech = np.full(1600, 0.08, dtype=np.float32)
        silence = np.full(16000, 0.0005, dtype=np.float32)
        combined = np.concatenate([speech, silence])
        out = normalize_audio(combined)
        self.assertLessEqual(float(np.max(np.abs(out))), 0.95)
        # Trailing silence should stay quiet rather than being boosted 14x.
        self.assertLess(float(np.max(np.abs(out[2000:]))), 0.05)

    def test_transcription_parameters_timings_and_private_log_redaction(self) -> None:
        hub = MagicMock()
        hub.is_available = True
        stt_ref: list[VoiceSTT] = []

        def _subscribe(_name: str, cb) -> bool:
            for _ in range(6):
                cb(np.full(1024, 0.15, dtype=np.float32), 0.15)
            stt_ref[0].stop_listening()
            return True

        hub.subscribe.side_effect = _subscribe
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "stt.log"
            stt = VoiceSTT(audio_hub=hub, log_path=log_path)
            stt.set_language("en")
            stt_ref.append(stt)

            fake_model = MagicMock()
            fake_model.transcribe.return_value = (
                iter([SimpleNamespace(text="Open notepad and check the weather")]),
                SimpleNamespace(language="en", language_probability=0.98),
            )
            transcripts: list[str] = []
            stt.transcript_ready.connect(transcripts.append)

            try:
                with patch.object(stt, "_get_model", return_value=fake_model):
                    stt._is_listening = True
                    stt._stop_event.clear()
                    stt._record_and_transcribe()
                    self._app.processEvents()
            finally:
                _close_stt_log_handlers()

            self.assertEqual(transcripts, ["Open notepad and check the weather"])
            kwargs = fake_model.transcribe.call_args.kwargs
            self.assertEqual(kwargs["language"], "en")
            self.assertEqual(kwargs["temperature"], 0.0)
            self.assertIsNone(kwargs["initial_prompt"])
            self.assertTrue(kwargs["vad_filter"])
            self.assertIn("record_ms", stt.last_timings)
            self.assertIn("transcribe_ms", stt.last_timings)
            self.assertEqual(stt.last_timings["language_det"], "en")

            log_text = log_path.read_text(encoding="utf-8")
            self.assertIn("transcribe_ms=", log_text)
            self.assertNotIn("Open notepad and check the weather", log_text)

    def test_short_click_noise_is_ignored_without_calling_whisper(self) -> None:
        hub = MagicMock()
        hub.is_available = True
        stt_ref: list[VoiceSTT] = []

        def _subscribe(_name: str, cb) -> bool:
            cb(np.full(1024, 0.15, dtype=np.float32), 0.15)  # 64ms < 250ms MIN_SPEECH_SEC
            stt_ref[0].stop_listening()
            return True

        hub.subscribe.side_effect = _subscribe
        stt = VoiceSTT(audio_hub=hub)
        stt_ref.append(stt)
        fake_model = MagicMock()
        errors: list[str] = []
        stt.error_occurred.connect(errors.append)

        with patch.object(stt, "_get_model", return_value=fake_model):
            stt._is_listening = True
            stt._stop_event.clear()
            stt._record_and_transcribe()
            self._app.processEvents()

        fake_model.transcribe.assert_not_called()
        self.assertEqual(len(errors), 1)


class VoiceLatencyTelemetryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def test_message_latency_summary_reports_exact_stage_spans(self) -> None:
        from core.latency import MessageLatency

        lat = MessageLatency("wake", "online", "gemini", "gemini-3.6-flash")
        lat.wake_detect_ms = 210
        lat.started = 100.0
        lat.stages.update(
            {
                "input": 100.0,
                "stt_record_start": 100.1,
                "voice_eos": 102.1,      # 2000ms recording
                "stt_start": 102.1,
                "stt_done": 105.1,       # 3000ms transcription
                "brain_sent": 105.2,
                "brain_first": 107.2,    # 2000ms TTFB
                "brain_done": 108.2,     # 3000ms total generation
                "tts_sent": 108.2,
                "tts_first": 108.7,      # 500ms TTS TTFB
                "tts_done": 111.7,       # 3000ms playback, 3500ms total TTS
                "done": 111.7,
            }
        )
        summary = lat.summary()
        self.assertIn("wake_detect=210ms", summary)
        self.assertIn("stt_record=2000ms", summary)
        self.assertIn("stt_transcribe=3000ms", summary)
        self.assertIn("brain_first=2000ms", summary)
        self.assertIn("brain_total=3000ms", summary)
        self.assertIn("tts_first=500ms", summary)
        self.assertIn("tts_play=3000ms", summary)
        self.assertIn("tts_total=3500ms", summary)

    def test_elevenlabs_emits_first_audio_played_on_first_pcm_chunk(self) -> None:
        from core.elevenlabs_tts import ElevenLabsTTS

        with tempfile.TemporaryDirectory() as tmp:
            tts = ElevenLabsTTS(Path(tmp))
            try:
                events: list[str] = []
                tts.first_audio_played.connect(lambda: events.append("first_audio"))

                fake_client = MagicMock()
                fake_client.text_to_speech.convert.return_value = iter([b"", b"\x00\x01\x02\x03", b"\x04\x05"])
                with (
                    patch.object(tts, "_get_client", return_value=fake_client),
                    patch("core.elevenlabs_tts.sd", None),
                ):
                    first_ms = tts._stream_once("Hello", "voice1", "eleven_multilingual_v2")
                    self._app.processEvents()

                self.assertIsNotNone(first_ms)
                self.assertEqual(events, ["first_audio"])
            finally:
                tts.shutdown()

    def test_voice_tts_emits_first_audio_played_when_speaking(self) -> None:
        from core.voice_tts import VoiceTTS

        fake_engine = MagicMock()
        fake_pyttsx3 = MagicMock()
        fake_pyttsx3.init.return_value = fake_engine
        tts = VoiceTTS()
        events: list[str] = []
        tts.first_audio_played.connect(lambda: events.append("first_audio"))
        tts._is_speaking = True

        with patch("core.voice_tts.pyttsx3", fake_pyttsx3):
            tts._run_tts("Testing telemetry")
            self._app.processEvents()

        self.assertEqual(events, ["first_audio"])
        fake_engine.say.assert_called_once_with("Testing telemetry")

    def test_wake_word_records_timings_without_transcript_or_audio(self) -> None:
        from core.wake_word import WakeWordService

        hub = MagicMock()
        hub.is_available = True
        svc = WakeWordService(audio_hub=hub)
        svc._running = True
        svc._paused = False
        svc._pending_audio = np.full(8000, 0.05, dtype=np.float32)
        svc._pending_queued_at = 0.0
        svc._utterance_ready.set()

        fake_seg = MagicMock()
        fake_seg.text = "Hey Eman"
        fake_model = MagicMock()
        fake_model.transcribe.return_value = ([fake_seg], MagicMock())
        svc.wake_detected.connect(lambda: setattr(svc, "_running", False))
        svc.command_detected.connect(lambda _cmd: setattr(svc, "_running", False))
        with (
            patch("core.wake_word.get_shared_whisper_model", return_value=fake_model),
            patch("core.wake_word.play_wake_chime"),
        ):
            svc._worker_loop()

        self.assertIn("wake_detect_ms", svc.last_timings)
        self.assertIn("transcribe_ms", svc.last_timings)
        self.assertTrue(svc.last_timings["matched"])
        self.assertNotIn("text", svc.last_timings)
        self.assertNotIn("audio", svc.last_timings)


if __name__ == "__main__":
    unittest.main()
