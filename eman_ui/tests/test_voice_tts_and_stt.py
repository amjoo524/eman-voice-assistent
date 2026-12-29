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


if __name__ == "__main__":
    unittest.main()
