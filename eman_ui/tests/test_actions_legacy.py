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


if __name__ == "__main__":
    unittest.main()
