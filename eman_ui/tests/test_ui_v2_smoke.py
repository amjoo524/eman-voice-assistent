from __future__ import annotations

import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QObject, Signal
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget
from PySide6.QtCore import QPoint

# Keep the offscreen smoke test isolated from optional runtime packages and secrets.
if "numpy" not in sys.modules:
    try:
        import numpy  # noqa: F401
    except ImportError:
        numpy_stub = types.ModuleType("numpy")
        numpy_stub.ndarray = object
        numpy_stub.float32 = float
        numpy_stub.uint8 = int
        numpy_stub.bool_ = bool
        numpy_stub.random = types.SimpleNamespace(Generator=object)
        sys.modules["numpy"] = numpy_stub
dotenv_stub = types.ModuleType("dotenv")
dotenv_stub.load_dotenv = lambda *_args, **_kwargs: None
sys.modules["dotenv"] = dotenv_stub
try:
    from google import genai as _genai  # noqa: F401
except ImportError:
    google_stub = types.ModuleType("google")
    google_stub.__path__ = []
    genai_stub = types.ModuleType("google.genai")
    genai_stub.types = types.SimpleNamespace()
    google_stub.genai = genai_stub
    sys.modules["google"] = google_stub
    sys.modules["google.genai"] = genai_stub
    sys.modules["google.genai.types"] = genai_stub.types

from app import main_window as main_window_module
from app import mini_widget as mini_widget_module
from core.chat_store import ChatStore
from core.settings_store import SettingsStore
from core.state_machine import AssistantMode, AssistantState
from core.tts_provider import NullTTS
from tests.qt_test_utils import close_main_window, ensure_qt_app


class _HoloStub(QWidget):
    def __init__(self, *_args: object, parent: QWidget | None = None, **_kwargs: object) -> None:
        super().__init__(parent)
        self.fps = 60.0

    def __getattr__(self, name: str) -> object:
        if name.startswith(("set_", "toggle_")):
            return lambda *_args, **_kwargs: None
        raise AttributeError(name)


class _BrainStub(QObject):
    reply_ready = Signal(str)
    error_occurred = Signal(str)
    request_cancelled = Signal()
    first_chunk = Signal(str)
    chunk_received = Signal(str)
    retry_occurred = Signal(int, int, float)
    backend_used = Signal(str)

    def __init__(self, _root: Path, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._model_name = "offline-smoke"
        self.is_busy = False
        self.ollama_enabled = False

    def has_api_key(self) -> bool:
        return True

    def can_answer(self) -> bool:
        return True

    def log_mode_decision(self, _message: str) -> None:
        return

    def cancel_current(self) -> None:
        return

    def shutdown(self) -> None:
        return

    def generate_reply(self, *_args: object, **_kwargs: object) -> None:
        self.reply_ready.emit("Smoke reply")


class _ProviderStub(NullTTS):
    has_api_key = False
    monthly_chars_used = 0

    def __init__(self, _root: Path, parent: QObject | None = None) -> None:
        super().__init__(parent)

    def __getattr__(self, name: str) -> object:
        if name.startswith(("set_", "start_", "stop_")):
            return lambda *_args, **_kwargs: None
        raise AttributeError(name)


class _AudioHubStub:
    def close(self) -> None:
        return


class _SttStub(QObject):
    listening_started = Signal()
    listening_stopped = Signal()
    transcribing_started = Signal()
    mic_level_changed = Signal(float)
    transcript_ready = Signal(str)
    error_occurred = Signal(str)
    is_testing = False
    is_listening = False

    def __init__(self, *_args: object, **kwargs: object) -> None:
        super().__init__(kwargs.get("parent"))

    def __getattr__(self, name: str) -> object:
        if name.startswith(("set_", "start_", "stop_")) or name in {"cancel", "shutdown"}:
            return lambda *_args, **_kwargs: None
        raise AttributeError(name)


class _WakeStub(QObject):
    wake_detected = Signal(bool)
    command_detected = Signal(str)
    score_updated = Signal(float)

    def __init__(self, *_args: object, **kwargs: object) -> None:
        super().__init__(kwargs.get("parent"))

    def __getattr__(self, _name: str) -> object:
        return lambda *_args, **_kwargs: None


class MainWindowSmokeTests(unittest.TestCase):
    def _make_window(self, temp: Path) -> main_window_module.MainWindow:
        settings_factory = lambda _path, parent=None: SettingsStore(temp / "settings.json", parent)
        chat_factory = lambda *_args, **_kwargs: ChatStore(temp / "chat_history.json")
        replacements = (
            (main_window_module, "SettingsStore", settings_factory),
            (main_window_module, "ChatStore", chat_factory),
            (main_window_module, "GeminiBackend", _BrainStub),
            (main_window_module, "ElevenLabsTTS", _ProviderStub),
            (main_window_module, "VoiceTTS", _ProviderStub),
            (main_window_module, "AudioInputHub", _AudioHubStub),
            (main_window_module, "VoiceSTT", _SttStub),
            (main_window_module, "WakeWordService", _WakeStub),
            (main_window_module, "HoloFigureWidget", _HoloStub),
            (mini_widget_module, "HoloFigureWidget", _HoloStub),
        )
        for module, name, value in replacements:
            patcher = patch.object(module, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        loader = patch.object(main_window_module.MainWindow, "_load_female_voices_async", lambda _self: None)
        loader.start()
        self.addCleanup(loader.stop)
        return main_window_module.MainWindow(Path(__file__).resolve().parents[1] / "assets")

    def test_main_window_offline_interaction_and_clean_close(self) -> None:
        app = ensure_qt_app()
        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory)
            window = self._make_window(temp)
            window.show()
            app.processEvents()

            window._on_user_send("typed smoke")
            window._on_user_send("voice smoke", from_voice=True)
            user_sources = [message.input_source for message in window.chat_store.messages if message.sender == "user"]
            self.assertEqual(user_sources[:2], ["typed", "voice"])
            window._on_brain_error("smoke error")
            self.assertIn("smoke error", [entry["text"] for entry in window.chat_panel._entries])
            window._on_user_send("thinking then reply")
            QTest.qWait(900)
            self.assertIn("thinking then reply", [entry["text"] for entry in window.chat_panel._entries])
            window.chat_panel.add_message("eman", "پراجیکٹ ستر فیصد (70%) مکمل ہے", "Urdu", False)

            window.settings_store.set_mode(AssistantMode.ONLINE)
            window.settings_store.set_mode(AssistantMode.OFFLINE)
            window.settings_store.set_language("ur")
            window.settings_store.set_language("hi")
            window.settings_store.set_language("ur-Latn")
            self.assertEqual(window.stt.is_listening, False)

            window.backend._level_timer.stop()
            window.backend._think_timer.stop()
            window.backend._speak_timer.stop()
            close_main_window(window)
            self.assertFalse(window.isVisible())

    def test_main_window_geometry_tracks_reference(self) -> None:
        app = ensure_qt_app()
        with tempfile.TemporaryDirectory() as directory:
            window = self._make_window(Path(directory))
            window.resize(1536, 1024)
            window.show()
            app.processEvents()
            reference = {
                "title": (15, 15, 1505, 66),
                "nav": (344, 252, 228, 54),
                "center": (660, 244, 310, 275),
                "status": (717, 469, 196, 38),
                "world": (15, 665, 962, 212),
                "chat": (991, 105, 529, 782),
                "suggestions": (15, 898, 1505, 86),
            }
            widgets = {
                "title": window.title_bar,
                "nav": window._node_memory,
                "center": window._holo_frame,
                "status": window.status_pill,
                "world": window.info_card,
                "chat": window.chat_panel,
                "suggestions": window.suggestions_bar,
            }
            for name, widget in widgets.items():
                point = widget.mapTo(window, QPoint(0, 0))
                actual = (point.x(), point.y(), widget.width(), widget.height())
                expected = reference[name]
                tolerances = (1536 * 0.03, 1024 * 0.03, 1536 * 0.03, 1024 * 0.03)
                with self.subTest(widget=name):
                    self.assertTrue(all(abs(a - e) <= t for a, e, t in zip(actual, expected, tolerances)),
                                    f"{name}: actual={actual}, reference={expected}")
                print(f"ui_v2 geometry {name}: {actual}")
            close_main_window(window)


if __name__ == "__main__":
    unittest.main()
