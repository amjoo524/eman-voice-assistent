"""Characterization tests for the original ActionRouter command dispatch."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from core.actions import ActionOutcome, ActionRouter


class _Store:
    def __init__(self, enabled: bool = True) -> None:
        self.enabled = enabled
        self.permission_checks: list[str] = []
        self.notes = "- Review the UI\n- Tune particles"

    def get_permission(self, name: str) -> bool:
        self.permission_checks.append(name)
        return self.enabled


class LegacyActionRouterTests(unittest.TestCase):
    """Pin current matching, dispatch, and permission behavior without acting."""

    def setUp(self) -> None:
        self.store = _Store()
        self.router = ActionRouter(self.store)

    def test_legacy_command_phrases_dispatch_to_the_current_handler(self) -> None:
        cases = (
            # Power and deletion are only inspected; their confirm callbacks are never run.
            ("shutdown", "_confirm_power", "files"),
            ("shut down", "_confirm_power", "files"),
            ("restart pc", "_confirm_power", "files"),
            ("reboot", "_confirm_power", "files"),
            ("delete report.txt", "_confirm_delete", "files"),
            ("delete folder demo", "_confirm_delete", "files"),
            ("delete file notes.txt", "_confirm_delete", "files"),
            ("play a song", "_play_local_song", "files"),
            ("play song", "_play_local_song", "files"),
            ("play music", "_play_local_song", "files"),
            ("play jazz", "_play_local_song", "files"),
            ("gaana", "_play_local_song", "files"),
            ("song play", "_play_local_song", "files"),
            ("volume down", "_adjust_volume", "system_control"),
            ("lower the volume", "_adjust_volume", "system_control"),
            ("decrease volume", "_adjust_volume", "system_control"),
            ("awaz kam", "_adjust_volume", "system_control"),
            ("volume up", "_adjust_volume", "system_control"),
            ("raise the volume", "_adjust_volume", "system_control"),
            ("increase volume", "_adjust_volume", "system_control"),
            ("awaz barha", "_adjust_volume", "system_control"),
            ("awaz tez", "_adjust_volume", "system_control"),
            ("mute", "_adjust_volume", "system_control"),
            ("mute this", "_adjust_volume", "system_control"),
            ("open notepad", "_open_app", "apps_access"),
            ("open calculator", "_open_app", "apps_access"),
            ("open explorer", "_open_app", "apps_access"),
            ("open music folder", "_open_folder", "files"),
        )
        for phrase, method, _permission in cases:
            with self.subTest(phrase=phrase, handler=method):
                with patch.object(
                    self.router,
                    method,
                    return_value=ActionOutcome(True, "dry-run"),
                ) as handler:
                    outcome = self.router.handle(phrase)
                self.assertTrue(outcome.handled)
                handler.assert_called_once()

    def test_permission_off_returns_before_any_platform_action(self) -> None:
        self.store.enabled = False
        cases = (
            ("volume down", "system_control"),
            ("open notepad", "apps_access"),
            ("open music folder", "files"),
            ("play music", "files"),
            ("delete report.txt", "files"),
            ("shutdown", "system_control"),
        )
        for phrase, permission in cases:
            with self.subTest(phrase=phrase):
                self.store.permission_checks.clear()
                outcome = self.router.handle(phrase)
                self.assertTrue(outcome.handled)
                self.assertTrue(outcome.is_error)
                self.assertIn(permission, self.store.permission_checks)
                self.assertIsNone(outcome.confirm_callback)

    def test_notes_command_returns_saved_notes_preview(self) -> None:
        for phrase in ("show today's tasks", "show todays tasks"):
            with self.subTest(phrase=phrase):
                outcome = self.router.handle(phrase)
                self.assertTrue(outcome.handled)
                self.assertIn("Review the UI; Tune particles", outcome.reply)

    def test_real_file_creation_calculator_project_followup_and_abandon(self) -> None:
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            self.router._file_base_dir = Path(tmp)
            # 1. Text file creation + verification
            out_txt = self.router.handle("create a text file named demo_notes.txt on Desktop with content Hello Eman")
            self.assertTrue(out_txt.handled)
            self.assertFalse(out_txt.is_error)
            expected_txt = Path(tmp) / "Desktop" / "demo_notes.txt"
            self.assertTrue(expected_txt.is_file())
            self.assertEqual(expected_txt.read_text(encoding="utf-8"), "Hello Eman")
            self.assertIn(str(expected_txt), out_txt.reply)

            # 2. Follow-up location query uses verified path
            out_where = self.router.handle("Where is the file?")
            self.assertTrue(out_where.handled)
            self.assertIn(str(expected_txt), out_where.reply)

            # 3. HTML/CSS/JS calculator project creation
            out_calc = self.router.handle("create an html css javascript calculator on Desktop")
            self.assertTrue(out_calc.handled)
            self.assertFalse(out_calc.is_error)
            for fname in ("index.html", "style.css", "script.js"):
                f = Path(tmp) / "Desktop" / "calculator" / fname
                self.assertTrue(f.is_file())
                self.assertGreater(f.stat().st_size, 0)
                self.assertIn(str(f), out_calc.reply)

            # 4. Topic abandonment does not delete created files
            out_drop = self.router.handle("Let it go")
            self.assertTrue(out_drop.handled)
            self.assertEqual((out_drop.payload or {}).get("kind"), "abandon_topic")
            self.assertTrue(expected_txt.is_file())

            # 5. Existing file is NOT overwritten silently (asks confirmation first)
            out_conflict = self.router.handle("create a text file named demo_notes.txt on Desktop with content New Content")
            self.assertTrue(out_conflict.handled)
            self.assertIsNotNone(out_conflict.confirm_callback)
            self.assertEqual(expected_txt.read_text(encoding="utf-8"), "Hello Eman")

            # 6. Follow-up "open it" opens the latest created file (calculator/index.html) and "try again"
            with patch("core.actions.os.startfile") as mock_open:
                out_open = self.router.handle("open it")
                self.assertTrue(out_open.handled)
                mock_open.assert_called_once_with(str(Path(tmp) / "Desktop" / "calculator" / "index.html"))

            out_retry = self.router.handle("try again")
            self.assertTrue(out_retry.handled)
            self.assertEqual((out_retry.payload or {}).get("kind"), "retry_last")

            # 7. File write-content intent ("inside test.txt write ...")
            out_write = self.router.handle("now inside test.txt write big paragraph about pakistan")
            self.assertTrue(out_write.handled)
            self.assertEqual((out_write.payload or {}).get("kind"), "llm_write_file")
            self.assertEqual((out_write.payload or {}).get("filename"), "test.txt")
            self.assertIn("pakistan", (out_write.payload or {}).get("topic", "").lower())

            # 8. Permission off blocks file creation safely
            self.store.enabled = False
            out_denied = self.router.handle("create a text file named blocked.txt on Desktop")
            self.assertTrue(out_denied.handled)
            self.assertTrue(out_denied.is_error)
            self.assertFalse((Path(tmp) / "Desktop" / "blocked.txt").exists())


if __name__ == "__main__":
    unittest.main()
