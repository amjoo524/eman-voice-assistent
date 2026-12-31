"""Capture offscreen Chat Panel v3 screenshots for visual review."""

from __future__ import annotations

import os
import sys
import tempfile
import types
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# Ensure eman_ui is on sys.path when invoked from repo root or eman_ui/
_EMAN_UI_DIR = Path(__file__).resolve().parents[1]
if str(_EMAN_UI_DIR) not in sys.path:
    sys.path.insert(0, str(_EMAN_UI_DIR))

# Isolate from optional runtime packages and .env secrets.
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

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QWidget

from app import main_window as main_window_module
from app import mini_widget as mini_widget_module
from core.chat_store import ChatStore
from core.session_store import ChatSessionStore
from core.settings_store import SettingsStore
from core.tts_provider import NullTTS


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
        self._model_name = "mock-screenshot"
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

    def generate_reply(self, prompt: object, *_args: object, **_kwargs: object) -> None:
        self.reply_ready.emit(f"Mock reply: {prompt}")


class _ProviderStub(NullTTS):
    has_api_key = False
    monthly_chars_used = 0

    def __init__(self, _root: Path, parent: QObject | None = None) -> None:
        super().__init__(parent)

    def __getattr__(self, name: str) -> object:
        if name.startswith(("set_", "start_", "stop_")) or name in {"shutdown", "cancel"}:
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


def main() -> list[Path]:
    repo_root = _EMAN_UI_DIR.parent
    out_dir = repo_root / "docs" / "screenshots" / "chat_v3"
    out_dir.mkdir(parents=True, exist_ok=True)

    app = QApplication.instance() or QApplication([])
    saved: list[Path] = []
    with tempfile.TemporaryDirectory() as tmp:
        temp = Path(tmp)
        replacements = (
            (main_window_module, "SettingsStore", lambda _p, parent=None: SettingsStore(temp / "settings.json", parent)),
            (main_window_module, "ChatStore", lambda *_a, **_k: ChatStore(temp / "chat_history.json")),
            (main_window_module, "ChatSessionStore", lambda *_a, **_k: ChatSessionStore(temp / "chat_sessions")),
            (main_window_module, "is_mock_brain_enabled", lambda: False),
            (main_window_module, "GeminiBackend", _BrainStub),
            (main_window_module, "ElevenLabsTTS", _ProviderStub),
            (main_window_module, "VoiceTTS", _ProviderStub),
            (main_window_module, "AudioInputHub", _AudioHubStub),
            (main_window_module, "VoiceSTT", _SttStub),
            (main_window_module, "WakeWordService", _WakeStub),
            (main_window_module, "HoloFigureWidget", _HoloStub),
            (mini_widget_module, "HoloFigureWidget", _HoloStub),
        )
        patches = [patch.object(mod, attr, val) for mod, attr, val in replacements]
        patches.append(patch.object(main_window_module.MainWindow, "_load_female_voices_async", lambda _self: None))
        for p in patches:
            p.start()
        try:
            win = main_window_module.MainWindow(_EMAN_UI_DIR / "assets")
            win.show()
            app.processEvents()

            targets = []
            p1 = out_dir / "01_empty_state.png"
            win.chat_panel.grab().save(str(p1))
            targets.append(p1)

            win.chat_panel.add_message("user", "Hello Eman", "English", True)
            win.chat_panel.add_message("eman", "System ready and online.", "English", True)
            app.processEvents()
            p2 = out_dir / "02_messages.png"
            win.chat_panel.grab().save(str(p2))
            targets.append(p2)

            win._on_open_history_popover()
            app.processEvents()
            p3 = out_dir / "03_history_popover.png"
            win.chat_panel.grab().save(str(p3))
            targets.append(p3)
            win._on_escape_pressed()

            win.chat_panel.toggle_console()
            app.processEvents()
            p4 = out_dir / "04_console.png"
            win.chat_panel.grab().save(str(p4))
            targets.append(p4)
            win._on_escape_pressed()

            win.chat_panel.toggle_expand()
            app.processEvents()
            p5 = out_dir / "05_expanded.png"
            win.grab().save(str(p5))
            targets.append(p5)
            win.chat_panel.toggle_expand()

            win.chat_panel.toggle_collapsed()
            app.processEvents()
            p6 = out_dir / "06_collapsed_rail.png"
            win.grab().save(str(p6))
            targets.append(p6)

            saved = targets
            win.close()
            win.deleteLater()
            app.processEvents()
        finally:
            for p in reversed(patches):
                p.stop()
    for p in saved:
        print(p)
    return saved


if __name__ == "__main__":
    main()
