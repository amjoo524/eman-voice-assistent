"""Unit tests for WhatsApp opening, intent parsing, confirmation, ambiguity, cancellation, and errors."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from PySide6.QtWidgets import QApplication

from core.actions import ActionRouter
from core.intents import match_intent
from core.settings_store import SettingsStore
from core.whatsapp_service import WhatsAppAutomationError, WhatsAppController
from tests.qt_test_utils import ensure_qt_app


class _FakeWhatsAppBackend:
    def __init__(self, matches: list[str] | None = None, ready_error: str = "", send_error: str = "") -> None:
        self._matches = matches if matches is not None else ["Ali Khan"]
        self._ready_error = ready_error
        self._send_error = send_error
        self.staged_calls: list[tuple[str, str]] = []
        self.sent_calls: list[tuple[str, str]] = []
        self.cleared = False

    def ensure_ready(self) -> None:
        if self._ready_error:
            raise WhatsAppAutomationError(self._ready_error)

    def find_matching_chats(self, _recipient: str) -> list[str]:
        return list(self._matches)

    def open_chat_and_stage_message(self, contact_name: str, message: str) -> str:
        self.staged_calls.append((contact_name, message))
        return message

    def send_staged_message(self, expected_contact: str, expected_message: str) -> None:
        if self._send_error:
            raise WhatsAppAutomationError(self._send_error)
        self.sent_calls.append((expected_contact, expected_message))

    def clear_staged_message(self) -> None:
        self.cleared = True


class WhatsAppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = ensure_qt_app()

    def test_whatsapp_intents_and_permissions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SettingsStore(Path(tmp) / "settings.json")
            router = ActionRouter(store)

            # Open WhatsApp matches open_app and enforces apps_access permission
            m_open = match_intent("Eman, WhatsApp kholo.", router.config)
            self.assertIsNotNone(m_open)
            self.assertEqual(m_open.intent, "open_app")

            blocked = router.handle("Eman, Ali ko message bhejo ke main 10 minute mein aa raha hoon.")
            self.assertTrue(blocked.handled)
            self.assertTrue(blocked.is_error)

            store.set_permission("apps_access", True)
            with unittest.mock.patch.dict(os.environ, {"EMAN_ACTIONS_DRY_RUN": "1"}):
                opened = router.handle("Eman, WhatsApp kholo.")
                self.assertTrue(opened.handled)
                self.assertIn("WhatsApp", opened.reply)

            need_msg = router.handle("Eman, Ali ko WhatsApp message bhejo.")
            self.assertEqual((need_msg.payload or {}).get("kind"), "whatsapp_need_message")
            self.assertEqual((need_msg.payload or {}).get("to"), "Ali")

            full_cmd = router.handle("Eman, Ali ko message bhejo ke main 10 minute mein aa raha hoon.")
            self.assertEqual((full_cmd.payload or {}).get("kind"), "whatsapp_send")
            self.assertEqual((full_cmd.payload or {}).get("to"), "Ali")
            self.assertEqual((full_cmd.payload or {}).get("message"), "main 10 minute mein aa raha hoon")

            cancel_cmd = router.handle("Eman, message cancel kar do.")
            self.assertEqual((cancel_cmd.payload or {}).get("kind"), "whatsapp_cancel")

    def test_ambiguous_recipient_prompts_and_never_sends(self) -> None:
        backend = _FakeWhatsAppBackend(matches=["Ali Khan", "Ali Raza"])
        ctrl = WhatsAppController(backend=backend)
        ambiguous: list[tuple[str, list, str]] = []
        ctrl.ambiguous_contacts.connect(lambda q, m, msg: ambiguous.append((q, m, msg)))

        ctrl.prepare_message("Ali", "Salam", async_mode=False)

        self.assertEqual(len(ambiguous), 1)
        self.assertEqual(ambiguous[0][1], ["Ali Khan", "Ali Raza"])
        self.assertEqual(backend.staged_calls, [])
        self.assertEqual(backend.sent_calls, [])

    def test_stage_confirm_and_send_flow(self) -> None:
        backend = _FakeWhatsAppBackend(matches=["Ali Khan"])
        ctrl = WhatsAppController(backend=backend)
        ready: list[tuple[str, str]] = []
        sent: list[tuple[str, str]] = []
        ctrl.ready_to_confirm.connect(lambda c, m: ready.append((c, m)))
        ctrl.message_sent.connect(lambda c, m: sent.append((c, m)))

        ctrl.prepare_message("Ali", "Main 10 minute mein aa raha hoon", async_mode=False)
        self.assertEqual(ready, [("Ali Khan", "Main 10 minute mein aa raha hoon")])
        self.assertEqual(backend.sent_calls, [])

        ctrl.confirm_send(async_mode=False)
        self.assertEqual(sent, [("Ali Khan", "Main 10 minute mein aa raha hoon")])
        self.assertEqual(backend.sent_calls, [("Ali Khan", "Main 10 minute mein aa raha hoon")])

    def test_cancel_before_send_clears_staged_draft(self) -> None:
        backend = _FakeWhatsAppBackend(matches=["Ali Khan"])
        ctrl = WhatsAppController(backend=backend)
        cancelled: list[str] = []
        ctrl.cancelled.connect(cancelled.append)

        ctrl.prepare_message("Ali", "Hello", async_mode=False)
        ctrl.cancel_pending()

        self.assertIsNone(ctrl.staged)
        self.assertTrue(backend.cleared)
        self.assertEqual(backend.sent_calls, [])
        self.assertEqual(len(cancelled), 1)

    def test_failure_handling_not_logged_in_or_missing_contact(self) -> None:
        not_logged = WhatsAppController(backend=_FakeWhatsAppBackend(ready_error="WhatsApp logged in nahi hai."))
        errs: list[str] = []
        not_logged.failed.connect(errs.append)
        not_logged.prepare_message("Ali", "Hi", async_mode=False)
        self.assertEqual(errs, ["WhatsApp logged in nahi hai."])

        no_contact = WhatsAppController(backend=_FakeWhatsAppBackend(matches=[]))
        errs2: list[str] = []
        no_contact.failed.connect(errs2.append)
        no_contact.prepare_message("Unknown", "Hi", async_mode=False)
        self.assertEqual(len(errs2), 1)
        self.assertIn("nahi mila", errs2[0])

    def test_clean_contact_title_strips_timestamp_and_preview(self) -> None:
        from core.whatsapp_service import PyWinAutoWhatsAppBackend

        self.assertEqual(
            PyWinAutoWhatsAppBackend._clean_contact_title("muhammad ikhlaq 6:56 am Thk ha"),
            "muhammad ikhlaq",
        )
        self.assertEqual(
            PyWinAutoWhatsAppBackend._clean_contact_title("muhammad ikhlaq 6:56 am"),
            "muhammad ikhlaq",
        )
        self.assertEqual(
            PyWinAutoWhatsAppBackend._clean_contact_title("Ali Khan Yesterday Hello"),
            "Ali Khan",
        )

    def test_timing_logs_omit_private_message_content(self) -> None:
        from core.whatsapp_service import _close_whatsapp_log_handlers

        secret_msg = "SUPER_PRIVATE_BODY_TEXT_123"
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "wa.log"
            backend = _FakeWhatsAppBackend(matches=["Ali Khan"])
            ctrl = WhatsAppController(backend=backend, log_path=log_path)
            try:
                ctrl.prepare_message("Ali", secret_msg, async_mode=False)
                ctrl.confirm_send(async_mode=False)
            finally:
                ctrl.shutdown()
                _close_whatsapp_log_handlers()

            content = log_path.read_text(encoding="utf-8")
            self.assertIn("stage=ensure_ready", content)
            self.assertIn("stage=contact_search", content)
            self.assertIn("stage=message_compose", content)
            self.assertIn("stage=confirm_send_and_verify", content)
            self.assertNotIn(secret_msg, content)

    def test_connect_window_reuses_existing_process_without_duplicate_launch(self) -> None:
        from core.whatsapp_service import PyWinAutoWhatsAppBackend

        backend = PyWinAutoWhatsAppBackend()
        fake_win = MagicMock()
        fake_win.is_minimized.return_value = True
        with (
            unittest.mock.patch("core.whatsapp_service._is_whatsapp_process_running", return_value=True),
            unittest.mock.patch.object(
                PyWinAutoWhatsAppBackend,
                "_pick_desktop_window",
                side_effect=[(None, []), (fake_win, ["WhatsApp"])],
            ),
            unittest.mock.patch("core.whatsapp_service.os.startfile") as mock_start,
            unittest.mock.patch("core.whatsapp_service.time.sleep", return_value=None),
        ):
            win = backend._connect_window()
            self.assertIs(win, fake_win)
            # When process is running but has no window yet, activating whatsapp: brings up the existing window.
            mock_start.assert_called_once_with("whatsapp:")
            fake_win.restore.assert_called_once()

    def test_roman_urdu_voice_command_and_async_worker_do_not_block(self) -> None:
        from PySide6.QtTest import QTest

        with tempfile.TemporaryDirectory() as tmp:
            store = SettingsStore(Path(tmp) / "settings.json")
            store.set_permission("apps_access", True)
            router = ActionRouter(store)
            outcome = router.handle("Eman, Hammad Raza ko message send kar ke Salam testing from Eman.")
            self.assertTrue(outcome.handled)
            self.assertEqual((outcome.payload or {}).get("kind"), "whatsapp_send")
            self.assertEqual((outcome.payload or {}).get("to"), "Hammad Raza")
            self.assertEqual((outcome.payload or {}).get("message"), "Salam testing from Eman")

            backend = _FakeWhatsAppBackend(matches=["Hammad Raza"])
            ctrl = WhatsAppController(backend=backend)
            ready: list[tuple[str, str]] = []
            ctrl.ready_to_confirm.connect(lambda c, m: ready.append((c, m)))
            try:
                ctrl.prepare_message(
                    outcome.payload["to"],
                    outcome.payload["message"],
                    async_mode=True,
                )
                for _ in range(30):
                    if ready:
                        break
                    QTest.qWait(20)
                self.assertEqual(ready, [("Hammad Raza", "Salam testing from Eman")])
            finally:
                ctrl.shutdown()

    def test_truncated_contact_matches_query_and_verifies_header(self) -> None:
        from core.whatsapp_service import PyWinAutoWhatsAppBackend

        self.assertTrue(
            PyWinAutoWhatsAppBackend._matches_recipient_label("Hammad ...", True, "Hammad Raza")
        )
        self.assertFalse(
            PyWinAutoWhatsAppBackend._matches_recipient_label("Ali ...", True, "Hammad Raza")
        )

        backend = PyWinAutoWhatsAppBackend()
        fake_win = MagicMock()
        fake_item = MagicMock()
        fake_compose = MagicMock()
        fake_compose.window_text.return_value = "Salam"
        backend._win = fake_win
        backend._contact_elements = {"Hammad ...": fake_item}
        backend._contact_truncated = {"Hammad ...": True}

        with (
            unittest.mock.patch.object(backend, "_get_window", return_value=fake_win),
            unittest.mock.patch.object(backend, "_find_compose_box", return_value=fake_compose),
            unittest.mock.patch.object(backend, "_clear_and_type"),
            unittest.mock.patch.object(backend, "_verify_opened_chat_header", return_value=None),
            unittest.mock.patch("core.whatsapp_service.time.sleep", return_value=None),
        ):
            with self.assertRaises(WhatsAppAutomationError):
                backend.open_chat_and_stage_message("Hammad ...", "Salam", expected_recipient="Hammad Raza")

    def test_numbered_selection_resolves_ambiguous_contacts(self) -> None:
        from app.main_window import MainWindow

        candidates = [
            "Hammad ... (+92 300 1111111)",
            "Hammad Ali (+92 301 2222222)",
            "Hammad Raza (+92 302 3333333)",
        ]
        self.assertEqual(
            MainWindow._resolve_numbered_choice("number 3", candidates),
            "Hammad Raza (+92 302 3333333)",
        )
        self.assertEqual(
            MainWindow._resolve_numbered_choice("2", candidates),
            "Hammad Ali (+92 301 2222222)",
        )

    def test_clear_staged_message_never_launches_whatsapp(self) -> None:
        from core.whatsapp_service import PyWinAutoWhatsAppBackend

        backend = PyWinAutoWhatsAppBackend()
        with unittest.mock.patch("core.whatsapp_service.os.startfile") as mock_start:
            backend.clear_staged_message()
            mock_start.assert_not_called()

    def test_confirm_before_send_defaults_true(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SettingsStore(Path(tmp) / "settings.json")
            self.assertTrue(store.whatsapp_confirm_before_send)

    def test_find_search_box_falls_back_when_previous_query_is_typed(self) -> None:
        from types import SimpleNamespace
        from core.whatsapp_service import PyWinAutoWhatsAppBackend

        e_search = MagicMock()
        e_search.window_text.return_value = "Hammad Raza"
        e_search.element_info = SimpleNamespace(name="Hammad Raza", automation_id="")
        e_search.rectangle.return_value = SimpleNamespace(top=90, left=80)

        e_compose = MagicMock()
        e_compose.window_text.return_value = ""
        e_compose.element_info = SimpleNamespace(name="Type a message", automation_id="")
        e_compose.rectangle.return_value = SimpleNamespace(top=700, left=500)

        fake_win = MagicMock()
        with unittest.mock.patch.object(
            PyWinAutoWhatsAppBackend, "_safe_descendants", return_value=[e_compose, e_search]
        ):
            found = PyWinAutoWhatsAppBackend._find_search_box(fake_win)
            self.assertIs(found, e_search)

    def test_clean_contact_title_strips_dates_and_missed_call(self) -> None:
        from core.whatsapp_service import PyWinAutoWhatsAppBackend

        self.assertEqual(
            PyWinAutoWhatsAppBackend._clean_contact_title("Sabir Bahi 20/12/2026 Missed voice call"),
            "Sabir Bahi",
        )
        self.assertEqual(
            PyWinAutoWhatsAppBackend._clean_contact_title("Sabir Bahi 20/12/2026"),
            "Sabir Bahi",
        )

    def test_select_ambiguous_candidate_does_not_research(self) -> None:
        backend = MagicMock()
        backend.find_matching_chats.return_value = [
            "Sabir Bahi (+92 300 1111111)",
            "Sabir Bahi (+92 301 2222222)",
        ]
        backend.open_chat_and_stage_message.return_value = "Salam testing from Eman"

        ctrl = WhatsAppController(backend=backend)
        ambiguous: list[tuple[str, list, str]] = []
        ready: list[tuple[str, str]] = []
        ctrl.ambiguous_contacts.connect(lambda q, m, msg: ambiguous.append((q, m, msg)))
        ctrl.ready_to_confirm.connect(lambda c, m: ready.append((c, m)))

        ctrl.prepare_message("Sabir Bahi", "Salam testing from Eman", async_mode=False)
        self.assertEqual(len(ambiguous), 1)
        self.assertEqual(backend.find_matching_chats.call_count, 1)

        chosen = ambiguous[0][1][1]
        ctrl.select_ambiguous_candidate(chosen, "Salam testing from Eman", expected_recipient="Sabir Bahi", async_mode=False)
        # Must NOT search again after user selects #2
        self.assertEqual(backend.find_matching_chats.call_count, 1)
        backend.open_chat_and_stage_message.assert_called_once_with(
            chosen, "Salam testing from Eman", expected_recipient="Sabir Bahi"
        )
        self.assertEqual(ready, [(chosen, "Salam testing from Eman")])

    def test_distinct_contacts_with_same_name_and_missing_phone_are_kept(self) -> None:
        from types import SimpleNamespace
        from core.whatsapp_service import PyWinAutoWhatsAppBackend

        r1 = MagicMock()
        r1.element_info = SimpleNamespace(name="Sabir Bahi 20/12/2026", automation_id="", control_type="ListItem", runtime_id=(1, 10))
        r2 = MagicMock()
        r2.element_info = SimpleNamespace(name="Sabir Bahi 19/12/2026", automation_id="", control_type="ListItem", runtime_id=(1, 20))

        backend = PyWinAutoWhatsAppBackend()
        fake_win = MagicMock()
        fake_search = MagicMock()
        with (
            unittest.mock.patch.object(backend, "_get_window", return_value=fake_win),
            unittest.mock.patch.object(backend, "_find_search_box", return_value=fake_search),
            unittest.mock.patch.object(backend, "_clear_and_type"),
            unittest.mock.patch.object(backend, "_find_sidebar_lists", return_value=[fake_win]),
            unittest.mock.patch.object(backend, "_iter_fast_uia", side_effect=lambda root, tid, max_items=40: [r1, r2] if (root is fake_win and tid == 50007) else []),
            unittest.mock.patch("core.whatsapp_service.time.sleep", return_value=None),
        ):
            matches = backend.find_matching_chats("Sabir Bahi")
            self.assertEqual(len(matches), 2)

    def test_urdu_and_english_whatsapp_slot_extraction(self) -> None:
        from core.intents import extract_whatsapp_slots

        to_ur, msg_ur = extract_whatsapp_slots("ایمان، حامد رضا کو واٹس ایپ میسج بھیجو کہ سلام")
        self.assertEqual(to_ur, "حامد رضا")
        self.assertEqual(msg_ur, "سلام")

        to_en, msg_en = extract_whatsapp_slots("Eman, send a WhatsApp message to Ali Khan saying I am on my way.")
        self.assertEqual(to_en, "Ali Khan")
        self.assertEqual(msg_en, "I am on my way")

    def test_styled_unicode_and_spaced_contact_matching_and_variants(self) -> None:
        from core.whatsapp_service import PyWinAutoWhatsAppBackend

        # Spaced & fullwidth Unicode truncated contact labels like in WhatsApp Desktop
        self.assertTrue(
            PyWinAutoWhatsAppBackend._matches_recipient_label("Q a i m B...", True, "Qaim Bro")
        )
        self.assertTrue(
            PyWinAutoWhatsAppBackend._matches_recipient_label("Ｑａｉｍ Ｂ...", True, "Qaim Bro")
        )
        variants = PyWinAutoWhatsAppBackend._build_search_variants("Qaim bro")
        self.assertIn("Qaim bro", variants)
        self.assertIn("qaim bro", variants)
        self.assertIn("Qaim Bro", variants)
        self.assertIn("Q a i m b r o", variants)

    def test_phase1_to_4_intents_and_open_chat_and_uncertain_send_guard(self) -> None:
        from core.intents import match_intent

        m_open = match_intent("Open Hammad's chat")
        self.assertIsNotNone(m_open)
        self.assertEqual(m_open.intent, "whatsapp_open_chat")
        self.assertEqual(m_open.slots["to"], "Hammad")

        m_unread = match_intent("Summarize unread messages")
        self.assertIsNotNone(m_unread)
        self.assertEqual(m_unread.intent, "whatsapp_unread")
        self.assertEqual(m_unread.slots["summarize"], "1")

        m_find = match_intent("Find the message where Ali mentioned the meeting")
        self.assertIsNotNone(m_find)
        self.assertEqual(m_find.intent, "whatsapp_read")
        self.assertEqual(m_find.slots["to"], "Ali")
        self.assertEqual(m_find.slots["query"], "meeting")

        m_file = match_intent("Send this PDF to Hammad")
        self.assertIsNotNone(m_file)
        self.assertEqual(m_file.intent, "whatsapp_file")

        m_rem = match_intent("Remind me at 6 PM to message Hammad")
        self.assertIsNotNone(m_rem)
        self.assertEqual(m_rem.intent, "whatsapp_reminder_add")

        # Uncertain send must block duplicate re-send
        backend = _FakeWhatsAppBackend(
            matches=["Hammad"],
            send_error="Message compose box se send hone ki tasdeeq nahi ho saki.",
        )
        ctrl = WhatsAppController(backend=backend)
        ctrl.prepare_message("Hammad", "Hello", async_mode=False)
        failed_msgs: list[str] = []
        ctrl.failed.connect(failed_msgs.append)
        ctrl.confirm_send(async_mode=False)
        self.assertEqual(len(failed_msgs), 1)
        self.assertTrue(ctrl._last_send_uncertain)

        # Even if staged again without cancel/reset, duplicate send is blocked
        ctrl._staged = type("S", (), {"contact": "Hammad", "message": "Hello"})()
        dup_errors: list[str] = []
        ctrl.failed.connect(dup_errors.append)
        ctrl.confirm_send(async_mode=False)
        self.assertTrue(any("Duplicate send" in e for e in dup_errors))

    def test_phase2_unread_summarize_and_phase3_file_validation(self) -> None:
        from core.whatsapp_service import summarize_whatsapp_messages

        summary = summarize_whatsapp_messages([
            {"chat": "Ali", "sender": "Ali", "text": "Can we have a meeting tomorrow at 5 PM?"},
            {"chat": "Agaicode Group", "sender": "Hammad", "text": "Report is ready."},
        ])
        self.assertIn("Summary (2 messages):", summary)
        self.assertIn("Questions:", summary)
        self.assertIn("Dates / Commitments / Follow-ups:", summary)

        # File validation rejects missing file without launching WhatsApp
        with tempfile.TemporaryDirectory() as tmp:
            backend = _FakeWhatsAppBackend(matches=["Hammad"])
            ctrl = WhatsAppController(backend=backend)
            errors: list[str] = []
            ctrl.failed.connect(errors.append)
            ctrl.prepare_file_send("Hammad", str(Path(tmp) / "nonexistent.pdf"), async_mode=False)
            self.assertTrue(errors)
            self.assertEqual(backend.staged_calls, [])

    def test_phase4_reminder_and_schedule_persistence_and_atomic_claim(self) -> None:
        import datetime as dt
        from core.whatsapp_store import WhatsAppStore, parse_reminder_datetime

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "wa.db"
            now = dt.datetime(2026, 12, 29, 10, 0, tzinfo=dt.timezone.utc)
            due, is_amb, _ = parse_reminder_datetime("at 6 PM", now=now)
            self.assertFalse(is_amb)
            self.assertEqual(due.hour, 18)

            store = WhatsAppStore(db_path)
            rem = store.add_reminder("Hammad", "Message Hammad", now - dt.timedelta(minutes=1))
            sched = store.add_schedule("Ali", "Salam", now - dt.timedelta(minutes=1))
            store.log_history("send_message", "completed", recipient="Ali", duration_ms=120)
            store.close()

            # Re-open from disk to verify persistence across restarts
            store2 = WhatsAppStore(db_path)
            claimed_rems = store2.claim_due_reminders(now=now)
            self.assertEqual(len(claimed_rems), 1)
            self.assertEqual(claimed_rems[0].id, rem.id)
            # Second claim must not duplicate
            self.assertEqual(store2.claim_due_reminders(now=now), [])

            claimed_scheds = store2.claim_due_schedules(now=now)
            self.assertEqual(len(claimed_scheds), 1)
            self.assertEqual(claimed_scheds[0].id, sched.id)
            self.assertEqual(claimed_scheds[0].status, "running")
            self.assertEqual(store2.claim_due_schedules(now=now), [])
            self.assertEqual(len(store2.list_history()), 1)
            store2.close()


if __name__ == "__main__":
    unittest.main()
