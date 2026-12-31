from __future__ import annotations

import unittest
import json
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtWidgets import QApplication

from core.chat_store import ChatStore
from core.state_machine import AssistantMode, AssistantState
from core.strings_en import tr_key
from core.settings_store import SettingsStore
from tests.qt_test_utils import close_widget, ensure_qt_app
from theme.theme import Fonts, Metrics, load_fonts
from widgets.dashboard import MyWorldCard, PortraitWidget, StatePill
from widgets.terminal_chat_panel import TerminalChatPanel


class UiV2WidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = ensure_qt_app()
        cls.assets = Path(__file__).resolve().parents[1] / "assets"

    def test_state_pill_renders_each_assistant_state(self) -> None:
        pill = StatePill()
        world = MyWorldCard(self.assets / "world.jpg")
        for state in AssistantState:
            with self.subTest(state=state):
                pill.set_state(state)
                world.set_state(state)
                key = f"status.{state.value}.pill"
                self.assertEqual(pill._label.text(), tr_key(key))
                self.assertNotEqual(pill._label.text(), key)
                self.assertEqual(world._status_value.text(), tr_key(key))
        pill.set_state(AssistantState.READY)
        pill.set_hands_free(True)
        self.assertEqual(pill._label.text(), tr_key("status.ready.pill"))

    def test_portrait_uses_local_asset_and_updates_state(self) -> None:
        portrait = PortraitWidget(self.assets / "portrait.png")
        self.assertFalse(portrait._source.isNull())
        portrait.set_state(AssistantState.THINKING)
        self.assertEqual(portrait._state, AssistantState.THINKING)

    def test_world_card_compact_mode_hides_quote_and_restores_it(self) -> None:
        card = MyWorldCard(self.assets / "world.jpg")
        card.set_compact(True)
        self.assertTrue(card._quote.isHidden())
        self.assertEqual(card._thumbnail.minimumWidth(), Metrics.WORLD_COMPACT_THUMB_WIDTH)
        card.set_compact(False)
        self.assertFalse(card._quote.isHidden())

    def test_center_display_choice_persists(self) -> None:
        with TemporaryDirectory() as directory:
            settings_path = Path(directory) / "settings.json"
            store = SettingsStore(settings_path)
            store.set_center_display("particles")
            loaded = SettingsStore(settings_path)
            self.assertEqual(loaded.center_display, "particles")

    def test_local_font_assets_load_for_all_scripts(self) -> None:
        loaded = set(load_fonts(self.assets / "fonts").values())
        self.assertTrue({Fonts.UI, Fonts.MONO, Fonts.URDU, Fonts.HINDI}.issubset(loaded))

    def test_world_mode_and_language_follow_settings(self) -> None:
        with TemporaryDirectory() as directory:
            store = SettingsStore(Path(directory) / "settings.json")
            card = MyWorldCard(self.assets / "world.jpg")
            store.mode_changed.connect(card.set_mode)
            store.language_changed.connect(card.set_language)
            card.mode_selected.connect(store.set_mode)
            card.language_selected.connect(store.set_language)
            mode_menu = card._build_mode_menu()
            mode_actions = mode_menu.actions()
            self.assertEqual(len(mode_actions), 3)
            self.assertTrue(mode_actions[2].isChecked())
            mode_actions[1].trigger()
            self.assertEqual(store.mode, AssistantMode.ONLINE)
            self.assertIn(tr_key("mode.online"), card._mode_value.text())

            language_actions = card._build_language_menu().actions()
            self.assertEqual(len(language_actions), 7)
            urdu_action = next(action for action in language_actions if action.text() == tr_key("world.language.ur"))
            urdu_action.trigger()
            self.assertEqual(store.language_code, "ur")
            self.assertIn(tr_key("world.language.ur"), card._language_value.text())

            store.set_mode(AssistantMode.OFFLINE)
            store.set_language("hi")
            self.assertIn(tr_key("mode.offline"), card._mode_value.text())
            self.assertIn(tr_key("world.language.hi"), card._language_value.text())

    def test_terminal_chat_submits_text_and_switches_tabs(self) -> None:
        panel = TerminalChatPanel()
        self.addCleanup(close_widget, panel)
        sent: list[str] = []
        panel.send_text.connect(sent.append)
        panel._input.setText("Play a song")
        panel._on_submit()
        self.assertEqual(sent, ["Play a song"])
        panel.set_tab(1)
        self.assertEqual(panel._stack.currentIndex(), 1)

    def test_terminal_chat_renders_message_with_metadata(self) -> None:
        panel = TerminalChatPanel()
        self.addCleanup(close_widget, panel)
        panel.add_message(
            "user", "پراجیکٹ status", "Roman Urdu", False,
            input_source="voice",
        )
        panel.add_message(
            "eman", "Done", "Roman Urdu", False, source="local", seconds=1.25,
        )
        rendered = panel._browser.toHtml()
        self.assertIn("پراجیکٹ", rendered)
        self.assertIn("voice", rendered)
        self.assertIn("local", rendered)

    def test_rtl_detection_uses_first_strong_character(self) -> None:
        cases = (
            ("آج موسم کیسا ہے؟", True),
            ("پراجیکٹ ستر فیصد (70%) مکمل ہے", True),
            ("Eman, volume kam karo", False),
            ("गाना चलाओ", False),
            ("English then آج موسم", False),
        )
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(TerminalChatPanel._rtl(text), expected)

    def test_input_history_keeps_latest_50_in_order(self) -> None:
        panel = TerminalChatPanel()
        self.addCleanup(close_widget, panel)
        for index in range(60):
            panel._input.setText(f"message {index}")
            panel._on_submit()
        self.assertEqual(len(panel._history), 50)
        panel._recall_history(-1)
        self.assertEqual(panel._input.text(), "message 59")
        panel._recall_history(-1)
        self.assertEqual(panel._input.text(), "message 58")
        panel._recall_history(1)
        self.assertEqual(panel._input.text(), "message 59")

    def test_live_chat_caps_entries_at_500(self) -> None:
        panel = TerminalChatPanel()
        self.addCleanup(close_widget, panel)
        started = time.perf_counter()
        for index in range(510):
            panel.add_message("user", f"Message {index}", "English", False)
        elapsed = time.perf_counter() - started
        self.assertEqual(len(panel._entries), 500)
        self.assertIn("Message 509", panel._entries[-1]["text"])
        print(f"ui_v2 live append: 510 messages in {elapsed:.3f}s")

    def test_old_chat_history_defaults_to_typed(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "chat.json"
            path.write_text(json.dumps([{
                "sender": "user", "text": "legacy", "language": "English", "is_online": False,
            }]), encoding="utf-8")
            self.assertEqual(ChatStore(path).messages[0].input_source, "typed")

    def test_thinking_timer_runs_only_while_waiting(self) -> None:
        panel = TerminalChatPanel()
        self.addCleanup(close_widget, panel)
        panel.set_thinking_active(True)
        self.assertTrue(panel._thinking_timer.isActive())
        panel.set_thinking_active(False)
        self.assertFalse(panel._thinking_timer.isActive())

    def test_clear_chat_button_and_reset_streaming_and_scrollbar(self) -> None:
        panel = TerminalChatPanel()
        self.addCleanup(close_widget, panel)
        hits: list[bool] = []
        panel.clear_chat_requested.connect(lambda: hits.append(True))
        panel._clear_btn.click()
        self.assertEqual(hits, [True])

        panel.set_thinking_active(True)
        panel.begin_streaming_message("English", source="ollama")
        panel.append_streaming_chunk("Partial stream `code` and https://example.com")
        self.assertIsNotNone(panel._streaming_index)

        panel.clear_messages()
        self.assertEqual(panel._entries, [])
        self.assertIsNone(panel._streaming_index)
        self.assertFalse(panel._thinking_timer.isActive())
        self.assertIn("QScrollBar::handle:vertical", panel._browser.styleSheet())
        self.assertIn("QScrollBar::add-page:vertical", panel._browser.styleSheet())

        # Clear ChatStore does not touch MemoryStore or Notes
        with TemporaryDirectory() as directory:
            store = ChatStore(Path(directory) / "chat.json")
            store.append("user", "Hello", "English", True)
            store.append("eman", "Hello", "English", True)
            store.append("eman", "Hello", "English", True)  # duplicate
            ctx = store.recent_context(limit=10)
            self.assertEqual(len(ctx), 2)
            store.clear()
            self.assertEqual(store.messages, [])

    def test_streaming_preserves_scroll_position_and_stays_at_bottom_without_jumping(self) -> None:
        panel = TerminalChatPanel()
        self.addCleanup(close_widget, panel)
        panel.resize(360, 420)
        panel.show()
        for i in range(18):
            panel.add_message("user", f"Line {i} " + ("word " * 10), "English", True)
        self.app.processEvents()

        bar = panel._browser.verticalScrollBar()
        bar.setValue(bar.maximum())
        observed_values: list[int] = []
        bar.valueChanged.connect(observed_values.append)

        # 1. Streaming while at bottom stays at bottom without jumping to 0
        panel.begin_streaming_message("English", source="ollama")
        for chunk in ("Hello ", "world, ", "streaming ", "response ", "continues smoothly."):
            panel.append_streaming_chunk(chunk)
            self.app.processEvents()
        self.assertEqual(bar.value(), bar.maximum())
        self.assertNotIn(0, observed_values)

        # 2. User scrolls up to read older messages: streaming must NOT pull them back down or reset to 0
        scrolled_up_pos = max(10, bar.maximum() // 3)
        bar.setValue(scrolled_up_pos)
        self.app.processEvents()
        panel.append_streaming_chunk(" More streamed text.")
        self.app.processEvents()
        self.assertEqual(bar.value(), scrolled_up_pos)
        self.assertTrue(panel._new_output.isVisible())

        panel.finish_streaming_message("eman", "Hello world, streaming response continues smoothly. More streamed text.", "English", True, source="ollama")
        self.app.processEvents()
        self.assertEqual(bar.value(), scrolled_up_pos)

        # 3. Stop button is immediately visible when thinking starts, Markdown renders, and clear shows empty state
        panel.set_thinking_active(True)
        self.assertTrue(panel._thinking_cancel.isVisible())
        panel.set_thinking_active(False)
        self.assertFalse(panel._thinking_cancel.isVisible())

        rendered = panel._mixed_html("Check **bold** and `inline` and https://example.com\n```python\nprint(1)\n```")
        self.assertIn("<b>bold</b>", rendered)
        self.assertIn("<code ", rendered)
        self.assertIn("<pre ", rendered)
        self.assertIn('href="https://example.com"', rendered)

        panel.clear_messages()
        self.assertEqual(panel._body_stack.currentIndex(), 0)
        panel.close()


if __name__ == "__main__":
    unittest.main()
