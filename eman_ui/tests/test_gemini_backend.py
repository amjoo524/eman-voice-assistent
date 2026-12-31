"""Unit tests for GeminiBackend streaming, error classification, cancellation, and shutdown."""

from __future__ import annotations

import concurrent.futures
import logging
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from PySide6.QtWidgets import QApplication

from core.gemini_backend import GeminiBackend, _GeminiWorker
from core.strings_en import tr_key


class GeminiBackendTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def test_classify_error_rate_limits_and_timeouts(self) -> None:
        msg_timeout, fb_timeout = _GeminiWorker._classify_error(TimeoutError("read timed out"))
        self.assertEqual(msg_timeout, tr_key("brain.err.network_or_timeout"))
        self.assertFalse(fb_timeout)

        exc_429_min = RuntimeError("429 RESOURCE_EXHAUSTED: rate limit per minute exceeded")
        msg_min, fb_min = _GeminiWorker._classify_error(exc_429_min)
        self.assertIn(tr_key("brain.err.rate_limit_minute"), msg_min)
        self.assertFalse(fb_min)

        exc_429_zero = RuntimeError("429 RESOURCE_EXHAUSTED: limit: 0 not available on the free tier")
        msg_zero, fb_zero = _GeminiWorker._classify_error(exc_429_zero)
        self.assertEqual(msg_zero, tr_key("brain.err.free_tier_unavailable"))
        self.assertTrue(fb_zero)

    def test_worker_streams_chunks_and_emits_finished(self) -> None:
        fake_client = MagicMock()
        fake_client.models.generate_content_stream.return_value = iter([
            SimpleNamespace(text="Hello "),
            SimpleNamespace(text="world!"),
        ])
        worker = _GeminiWorker(
            client=fake_client,
            api_key="test-key",
            model_name="gemini-3.8-flash",
            fallback_model="",
            messages=[{"role": "user", "text": "Hi"}],
            request_id=1,
            read_timeout_sec=10.0,
            logger=MagicMock(),
        )
        chunks: list[str] = []
        finished: list[str] = []
        first_hits: list[bool] = []
        worker.signals.first_chunk.connect(lambda: first_hits.append(True))
        worker.signals.chunk_received.connect(chunks.append)
        worker.signals.finished.connect(finished.append)

        worker.run()
        self._app.processEvents()

        self.assertEqual(first_hits, [True])
        self.assertEqual(chunks, ["Hello ", "world!"])
        self.assertEqual(finished, ["Hello world!"])

    def test_worker_timeout_emits_failed(self) -> None:
        fake_client = MagicMock()
        worker = _GeminiWorker(
            client=fake_client,
            api_key="test-key",
            model_name="gemini-3.8-flash",
            fallback_model="",
            messages=[{"role": "user", "text": "Hi"}],
            request_id=2,
            read_timeout_sec=5.0,
            logger=MagicMock(),
        )
        failed: list[str] = []
        worker.signals.failed.connect(failed.append)

        with patch.object(worker, "_run_with_timeout", side_effect=concurrent.futures.TimeoutError()):
            worker.run()
        self._app.processEvents()

        self.assertEqual(failed, [tr_key("brain.err.network_or_timeout")])

    def test_worker_cancel_emits_cancelled(self) -> None:
        fake_client = MagicMock()
        worker = _GeminiWorker(
            client=fake_client,
            api_key="test-key",
            model_name="gemini-3.8-flash",
            fallback_model="",
            messages=[{"role": "user", "text": "Hi"}],
            request_id=3,
            read_timeout_sec=5.0,
            logger=MagicMock(),
        )
        cancelled: list[bool] = []
        worker.signals.cancelled.connect(lambda: cancelled.append(True))
        worker.cancel()
        worker.run()
        self._app.processEvents()

        self.assertEqual(cancelled, [True])

    def test_backend_shutdown_closes_client_and_clears_queue(self) -> None:
        self.addCleanup(GeminiBackend._close_log_handlers)
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}):
            backend = GeminiBackend(Path(tmp))
            mock_client = MagicMock()
            backend._client = mock_client
            backend._queue.append(([{"role": "user", "text": "queued"}], "English"))

            backend.shutdown()

            self.assertEqual(len(backend._queue), 0)
            self.assertIsNone(backend._client)
            mock_client.close.assert_called_once()
            self.assertEqual(logging.getLogger("eman.gemini_backend").handlers, [])

    def test_ollama_primary_streams_and_answers_without_calling_gemini(self) -> None:
        import io
        import json

        ndjson = (
            json.dumps({"message": {"content": "Assalam "}, "done": False}).encode("utf-8") + b"\n"
            + json.dumps({"message": {"content": "o Alaikum!"}, "done": True}).encode("utf-8") + b"\n"
        )
        fake_resp = io.BytesIO(ndjson)
        fake_resp.status = 200  # type: ignore[attr-defined]
        fake_resp.__enter__ = lambda s=fake_resp: s  # type: ignore[attr-defined]
        fake_resp.__exit__ = lambda *_a: None  # type: ignore[attr-defined]

        fake_client = MagicMock()
        worker = _GeminiWorker(
            client=fake_client,
            api_key="test-key",
            model_name="gemini-3.8-flash",
            fallback_model="",
            messages=[{"role": "user", "text": "Hi"}],
            request_id=10,
            read_timeout_sec=10.0,
            logger=MagicMock(),
            ollama_enabled=True,
            ollama_host="http://localhost:11434",
            ollama_model="qwen3:1.7b",
            ollama_timeout_sec=5.0,
        )
        chunks: list[str] = []
        finished: list[str] = []
        backends: list[str] = []
        worker.signals.chunk_received.connect(chunks.append)
        worker.signals.finished.connect(finished.append)
        worker.signals.backend_used.connect(backends.append)

        with patch("core.ollama_client.urllib.request.urlopen", return_value=fake_resp):
            worker.run()
        self._app.processEvents()

        self.assertEqual(backends, ["ollama"])
        self.assertEqual(chunks, ["Assalam ", "o Alaikum!"])
        self.assertEqual(finished, ["Assalam o Alaikum!"])
        fake_client.models.generate_content_stream.assert_not_called()

    def test_ollama_unavailable_falls_back_to_gemini(self) -> None:
        import urllib.error

        fake_client = MagicMock()
        fake_client.models.generate_content_stream.return_value = iter([
            SimpleNamespace(text="Gemini fallback reply"),
        ])
        worker = _GeminiWorker(
            client=fake_client,
            api_key="test-key",
            model_name="gemini-3.8-flash",
            fallback_model="",
            messages=[{"role": "user", "text": "Hi"}],
            request_id=11,
            read_timeout_sec=10.0,
            logger=MagicMock(),
            ollama_enabled=True,
            ollama_host="http://localhost:11434",
            ollama_model="qwen3:1.7b",
            ollama_timeout_sec=5.0,
        )
        finished: list[str] = []
        backends: list[str] = []
        retries: list[str] = []
        worker.signals.finished.connect(finished.append)
        worker.signals.backend_used.connect(backends.append)
        worker.signals.retry.connect(retries.append)

        with patch("core.ollama_client.urllib.request.urlopen", side_effect=urllib.error.URLError("connection refused")):
            worker.run()
        self._app.processEvents()

        self.assertEqual(retries, ["fallback"])
        self.assertEqual(backends, ["gemini"])
        self.assertEqual(finished, ["Gemini fallback reply"])

    def test_both_ollama_and_gemini_unavailable_emits_error(self) -> None:
        worker = _GeminiWorker(
            client=None,
            api_key="",
            model_name="gemini-3.8-flash",
            fallback_model="",
            messages=[{"role": "user", "text": "Hi"}],
            request_id=12,
            read_timeout_sec=10.0,
            logger=MagicMock(),
            ollama_enabled=True,
            ollama_host="http://localhost:11434",
            ollama_model="qwen3:1.7b",
            ollama_timeout_sec=5.0,
        )
        failed: list[str] = []
        worker.signals.failed.connect(failed.append)

        with patch("core.ollama_client.urllib.request.urlopen", side_effect=TimeoutError("timed out")):
            worker.run()
        self._app.processEvents()

        self.assertEqual(failed, [tr_key("brain.err.network_or_timeout")])

    def test_offline_mode_ollama_down_uses_offline_stub_without_gemini(self) -> None:
        fake_client = MagicMock()
        worker = _GeminiWorker(
            client=fake_client,
            api_key="test-key",
            model_name="gemini-3.8-flash",
            fallback_model="",
            messages=[{"role": "user", "text": "Hi"}],
            request_id=13,
            read_timeout_sec=10.0,
            logger=MagicMock(),
            ollama_enabled=True,
            ollama_host="http://localhost:11434",
            ollama_model="qwen3:1.7b",
            ollama_timeout_sec=5.0,
            allow_gemini_fallback=False,
            offline_fallback_reply="Offline stub reply",
        )
        finished: list[str] = []
        backends: list[str] = []
        worker.signals.finished.connect(finished.append)
        worker.signals.backend_used.connect(backends.append)

        with patch("core.ollama_client.urllib.request.urlopen", side_effect=TimeoutError("timed out")):
            worker.run()
        self._app.processEvents()

        self.assertEqual(backends, ["local brain"])
        self.assertEqual(finished, ["Offline stub reply"])
        fake_client.models.generate_content_stream.assert_not_called()

    def test_stale_worker_result_is_ignored_after_cancel_or_newer_request(self) -> None:
        self.addCleanup(GeminiBackend._close_log_handlers)
        with tempfile.TemporaryDirectory() as tmp:
            backend = GeminiBackend(Path(tmp))
            try:
                stale_worker = _GeminiWorker(
                    client=None,
                    api_key="",
                    model_name="gemini-3.8-flash",
                    fallback_model="",
                    messages=[{"role": "user", "text": "old"}],
                    request_id=1,
                    read_timeout_sec=5.0,
                    logger=MagicMock(),
                )
                backend._active_worker = stale_worker
                backend._latest_request_id = 2  # newer request or cancel invalidated id=1

                replies: list[str] = []
                chunks: list[str] = []
                backend.reply_ready.connect(replies.append)
                backend.chunk_received.connect(chunks.append)

                backend._emit_if_current(1, backend.chunk_received.emit, "stale chunk")
                backend._on_worker_done(stale_worker, reply="stale reply")
                self._app.processEvents()

                self.assertEqual(chunks, [])
                self.assertEqual(replies, [])
            finally:
                backend.shutdown()


if __name__ == "__main__":
    unittest.main()
