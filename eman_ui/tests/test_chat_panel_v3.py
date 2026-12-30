from __future__ import annotations

import ast
import json
import logging
import os
import sys
import tempfile
import threading
import types
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QShortcut
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

# Isolate headless tests from optional runtime packages and .env secrets.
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
from core.session_store import ChatSessionStore
from core.settings_store import SettingsStore
from core.state_machine import AssistantMode
from core.tts_provider import NullTTS
from tests.qt_test_utils import close_main_window, close_widget, ensure_qt_app
from theme.theme import Metrics
from widgets.chat_history_popover import ChatHistoryPopover
from widgets.eman_console import EmanConsole, mask_secrets
from widgets.terminal_chat_panel import TerminalChatPanel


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
        self._model_name = "offline-test"
        self.is_busy = False
        self.ollama_enabled = False
        self.prompts_seen: list[str] = []
        self.defer_reply = False

    def has_api_key(self) -> bool:
        return True

    def can_answer(self) -> bool:
        return True

    def log_mode_decision(self, _message: str) -> None:
        return

    def cancel_current(self) -> None:
        self.is_busy = False
        self.request_cancelled.emit()

    def shutdown(self) -> None:
        return

    def generate_reply(self, prompt: str, *_args: object, **_kwargs: object) -> None:
        self.prompts_seen.append(prompt)
        if self.defer_reply:
            self.is_busy = True
            return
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


class ChatSessionStoreTests(unittest.TestCase):
    def test_a_migration_preserves_bak_and_skips_corrupt_session(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            legacy_path = root / "chat_history.json"
            sessions_dir = root / "chat_sessions"
            legacy_payload = [
                {
                    "id": "m1",
                    "sender": "user",
                    "text": "Salam Eman",
                    "timestamp": "2026-12-20T10:00:00",
                    "language": "Roman Urdu",
                    "is_online": True,
                    "input_source": "typed",
                },
                {
                    "id": "m2",
                    "sender": "eman",
                    "text": "Walaikum assalam!",
                    "timestamp": "2026-12-20T10:00:05",
                    "language": "Roman Urdu",
                    "is_online": True,
                    "input_source": "typed",
                },
            ]
            legacy_path.write_text(json.dumps(legacy_payload, ensure_ascii=False), encoding="utf-8")

            store = ChatSessionStore(sessions_dir, legacy_history_path=legacy_path)
            bak_path = root / "chat_history.json.bak"
            self.assertTrue(bak_path.exists())
            sessions = store.list_sessions()
            self.assertEqual(len(sessions), 1)
            self.assertEqual(sessions[0].title, "Previous conversation")
            self.assertEqual(len(sessions[0].messages), 2)

            # Corrupt JSON in chat_sessions/ must be skipped cleanly.
            (sessions_dir / "broken.json").write_text("{not valid json", encoding="utf-8")
            reloaded = ChatSessionStore(sessions_dir, legacy_history_path=legacy_path)
            self.assertEqual(len(reloaded.list_sessions()), 1)

    def test_b_new_open_rename_delete_and_multilingual_search(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = ChatSessionStore(Path(tmp) / "chat_sessions")
            s1 = store.new_session()
            store.append_message("user", "Hello English world", "English", True, session_id=s1.id)

            s2 = store.new_session()
            store.append_message("user", "Mujhe kal ka mausam batao", "Roman Urdu", True, session_id=s2.id)

            s3 = store.new_session()
            store.append_message("user", "سلام ایمان کیسے ہو", "Urdu", True, session_id=s3.id)

            s4 = store.new_session()
            store.append_message("user", "नमस्ते ईमान", "Hindi", True, session_id=s4.id)

            self.assertTrue(store.rename_session(s2.id, "Mausam Update"))
            self.assertEqual(store.open_session(s2.id).title, "Mausam Update")

            self.assertEqual([s.id for s in store.search_sessions("English")], [s1.id])
            self.assertEqual([s.id for s in store.search_sessions("mausam")], [s2.id])
            self.assertEqual([s.id for s in store.search_sessions("سلام")], [s3.id])
            self.assertEqual([s.id for s in store.search_sessions("नमस्ते")], [s4.id])

            self.assertTrue(store.delete_session(s1.id))
            self.assertIsNone(store.open_session(s1.id))
            self.assertEqual(len(store.list_sessions()), 3)


class ChatPanelV3WidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = ensure_qt_app()

    def _make_panel(self) -> TerminalChatPanel:
        panel = TerminalChatPanel()
        panel.resize(440, 760)
        self.addCleanup(close_widget, panel)
        return panel

    def test_d_empty_state_toggles_with_messages_and_clear_view(self) -> None:
        panel = self._make_panel()
        try:
            self.assertEqual(panel._body_stack.currentIndex(), 0)
            panel.add_message("user", "Test prompt", "English", True)
            self.assertEqual(panel._body_stack.currentIndex(), 1)
            panel.clear_messages()
            self.assertEqual(panel._body_stack.currentIndex(), 0)
        finally:
            panel.close()

    def test_i_send_button_state_and_paperclip_disabled(self) -> None:
        panel = self._make_panel()
        try:
            self.assertFalse(panel._attach_btn.isEnabled())
            self.assertEqual(panel._attach_btn.toolTip(), "Coming soon")

            self.assertFalse(panel._send_btn.isEnabled())
            panel._input.setText("   ")
            self.assertFalse(panel._send_btn.isEnabled())
            panel._input.setText("Hello Eman")
            self.assertTrue(panel._send_btn.isEnabled())

            panel.set_thinking_active(True)
            self.assertTrue(panel._send_btn.isEnabled())
            self.assertTrue(panel._is_waiting)
            panel.set_thinking_active(False)
            self.assertFalse(panel._is_waiting)
        finally:
            panel.close()

    def test_b_history_popover_inline_delete_and_rename(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = ChatSessionStore(Path(tmp) / "chat_sessions")
            now = datetime.now()
            s1 = store.new_session()
            store.append_message("user", "Today message", "English", True, session_id=s1.id)
            s2 = store.new_session()
            store.append_message("user", "Yesterday message", "English", True, session_id=s2.id)
            s2.updated_at = (now - timedelta(days=1)).isoformat(timespec="seconds")
            store._save_session(s2)

            pop = ChatHistoryPopover()
            pop.show()
            renamed: list[tuple[str, str]] = []
            deleted: list[str] = []
            pop.session_renamed.connect(lambda sid, title: renamed.append((sid, title)))
            pop.session_deleted.connect(deleted.append)

            pop.set_sessions(store.list_sessions(), s1.id)
            self.assertGreaterEqual(pop._list.count(), 4)  # Today + row + Yesterday + row

            # Inline delete confirmation requires arm + confirm (two steps).
            pop._request_delete(s2.id)
            self.assertEqual(pop._pending_delete_id, s2.id)
            self.assertTrue(pop._confirm_bar.isVisible())
            self.assertEqual(deleted, [])
            pop._confirm_delete()
            self.assertEqual(deleted, [s2.id])

            # Rename trigger emits signal when committed.
            pop._start_rename(s1.id)
            self.assertTrue(pop._rename_bar.isVisible())
            pop._rename_input.setText("Renamed Chat")
            pop._commit_rename()
            self.assertEqual(renamed, [(s1.id, "Renamed Chat")])
            pop.close()

    def test_e_and_f_console_commands_security_masking_cap_and_timer(self) -> None:
        # Static source audit: zero shell execution primitives in widgets/eman_console.py
        console_src = (Path(__file__).resolve().parents[1] / "widgets" / "eman_console.py").read_text(encoding="utf-8")
        tree = ast.parse(console_src)
        forbidden_names = {"subprocess", "eval", "exec"}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertNotIn(alias.name, forbidden_names)
            elif isinstance(node, ast.ImportFrom):
                self.assertNotIn(node.module, forbidden_names)
            elif isinstance(node, ast.Attribute) and node.attr == "system":
                self.fail("os.system is forbidden in EmanConsole")
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                self.assertNotIn(node.func.id, {"eval", "exec"})
        self.assertNotIn("shell=True", console_src)

        masked = mask_secrets(
            "GEMINI_API_KEY=AIzaSyDummySecretValue12345 "
            "ELEVENLABS_API_KEY=sk_dummy_secret_value_67890"
        )
        self.assertNotIn("AIzaSyDummySecretValue12345", masked)
        self.assertNotIn("sk_dummy_secret_value_67890", masked)
        self.assertIn("[REDACTED]", masked)

        with tempfile.TemporaryDirectory() as tmp:
            con = EmanConsole(
                base_dir=Path(tmp),
                status_provider=lambda: {
                    "mode": "online",
                    "language": "English",
                    "state": "ready",
                    "model": "qwen3:1.7b",
                    "voice": "off",
                },
            )
            try:
                self.assertFalse(con._batch_timer.isActive())
                con.show()
                QApplication.processEvents()
                self.assertTrue(con._batch_timer.isActive())
                con.hide()
                QApplication.processEvents()
                self.assertFalse(con._batch_timer.isActive())

                self.assertIn("/help", con.execute_command("/help"))
                self.assertIn("mode=online", con.execute_command("/status"))
                unknown = con.execute_command("/doesnotexist")
                self.assertIn("Unknown command", unknown)

                # 1000-line cap enforcement
                for i in range(1150):
                    con.append_line(f"line {i}", "info")
                self.assertEqual(len(con._lines), 1000)
            finally:
                con.shutdown()
                con.close()


class ChatPanelV3MainWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = ensure_qt_app()

    def _make_window(self, temp: Path) -> tuple[main_window_module.MainWindow, _BrainStub]:
        settings_factory = lambda _path, parent=None: SettingsStore(temp / "settings.json", parent)
        chat_factory = lambda *_args, **_kwargs: ChatStore(temp / "chat_history.json")
        session_factory = lambda *_args, **_kwargs: ChatSessionStore(
            temp / "chat_sessions",
            legacy_history_path=temp / "chat_history.json",
        )
        replacements = (
            (main_window_module, "SettingsStore", settings_factory),
            (main_window_module, "ChatStore", chat_factory),
            (main_window_module, "ChatSessionStore", session_factory),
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
        self.addCleanup(lambda: [p.stop() for p in reversed(patches)])
        win = main_window_module.MainWindow(Path(__file__).resolve().parents[1] / "assets")
        win.settings_store.set_mode(AssistantMode.ONLINE)
        self.addCleanup(close_main_window, win)
        return win, win.brain  # type: ignore[return-value]

    def test_c_late_reply_isolation_across_sessions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            win, brain = self._make_window(Path(tmp))
            brain.defer_reply = True
            s1_id = win.session_store.active_session_id
            win._on_user_send("Message for session one", False, False)

            # User creates a second session before the reply arrives.
            win._on_new_chat_session()
            s2_id = win.session_store.active_session_id
            self.assertNotEqual(s1_id, s2_id)
            self.assertEqual(win.chat_panel._body_stack.currentIndex(), 0)

            # Late reply for session 1 arrives now.
            brain.reply_ready.emit("Late reply for session one")
            QApplication.processEvents()

            # Active view (session 2) must stay clean/empty.
            self.assertEqual(win.chat_panel._body_stack.currentIndex(), 0)
            s1 = win.session_store.open_session(s1_id)
            self.assertIsNotNone(s1)
            self.assertTrue(any(m.text == "Late reply for session one" for m in s1.messages))

    def test_g_and_h_expand_collapse_rail_and_unique_shortcuts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            win, _brain = self._make_window(Path(tmp))
            win.show()
            QApplication.processEvents()

            # Verify no duplicate QShortcut key sequences on MainWindow.
            sequences = [s.key().toString() for s in win.findChildren(QShortcut) if s.key().toString()]
            self.assertEqual(len(sequences), len(set(sequences)))

            # Expand hides voice hub & info card; collapse restores them.
            win.chat_panel.toggle_expand()
            QApplication.processEvents()
            self.assertTrue(win.chat_panel._expanded)
            self.assertTrue(win._voice_hub.isHidden())
            self.assertTrue(win.info_card.isHidden())

            win.chat_panel.toggle_expand()
            QApplication.processEvents()
            self.assertFalse(win.chat_panel._expanded)
            self.assertFalse(win._voice_hub.isHidden())
            self.assertFalse(win.info_card.isHidden())

            # Collapse rail sets width to CHAT_RAIL_WIDTH and marks unread dot on new eman reply.
            win.chat_panel.toggle_collapsed()
            QApplication.processEvents()
            self.assertTrue(win.chat_panel._collapsed)
            self.assertEqual(win.chat_panel.width(), Metrics.CHAT_RAIL_WIDTH)
            win.chat_panel.add_message("eman", "Background reply", "English", True)
            self.assertTrue(win.chat_panel._has_unread_while_collapsed)
            win.chat_panel.toggle_collapsed()
            self.assertFalse(win.chat_panel._has_unread_while_collapsed)

            # Esc priority order: history popover -> console -> expand
            win._on_open_history_popover()
            self.assertTrue(win.chat_panel.history_popover.isVisible())
            win._on_escape_pressed()
            self.assertFalse(win.chat_panel.history_popover.isVisible())

            win.chat_panel.toggle_console()
            self.assertTrue(win.chat_panel.console_widget.isVisible())
            win._on_escape_pressed()
            self.assertFalse(win.chat_panel.console_widget.isVisible())

    def test_j_and_k_mainwindow_offscreen_smoke_and_console(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            win, brain = self._make_window(Path(tmp))
            win.show()
            QApplication.processEvents()

            for idx in range(3):
                win._on_new_chat_session()
                win._on_user_send(f"Hello session {idx}", False, False)
                QApplication.processEvents()

            self.assertEqual(len(brain.prompts_seen), 3)
            self.assertEqual(len(win.session_store.list_sessions()), 3)

            win.chat_panel.toggle_console()
            status_out = win.chat_panel.console_widget.execute_command("/status")
            help_out = win.chat_panel.console_widget.execute_command("/help")
            self.assertIn("mode=", status_out)
            self.assertIn("/status", help_out)
            # Unknown slash command must not go to brain.
            win.chat_panel.console_widget._cmd_input.setText("/unknowncmd")
            win.chat_panel.console_widget._on_submit()
            self.assertEqual(len(brain.prompts_seen), 3)

            win.chat_panel.toggle_expand()
            win.chat_panel.toggle_collapsed()
            QApplication.processEvents()

    def test_mainwindow_open_close_five_times_leaves_no_handlers_or_threads(self) -> None:
        from widgets.eman_console import _ConsoleLogHandler

        for i in range(5):
            with tempfile.TemporaryDirectory() as tmp:
                win, _brain = self._make_window(Path(tmp))
                win.show()
                QApplication.processEvents()
                close_main_window(win)

        for logger_name in ("", "eman.gemini_backend", "eman.actions", "eman.whatsapp", "eman.voice_stt"):
            handlers = logging.getLogger(logger_name).handlers
            self.assertFalse(
                any(isinstance(h, _ConsoleLogHandler) for h in handlers),
                f"Leaked _ConsoleLogHandler on logger {logger_name!r}",
            )
            self.assertFalse(
                any(getattr(h, "_eman_wa_owned", False) or getattr(h, "_eman_stt_owned", False) for h in handlers),
                f"Leaked file log handler on logger {logger_name!r}",
            )
        eman_threads = [t for t in threading.enumerate() if t.is_alive() and "eman" in t.name.lower()]
        self.assertEqual(eman_threads, [])


if __name__ == "__main__":
    unittest.main()
