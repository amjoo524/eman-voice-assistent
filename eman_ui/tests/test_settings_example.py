from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from core.settings_store import SettingsStore


class SettingsExampleTests(unittest.TestCase):
    def test_missing_settings_are_created_from_the_example(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            settings_path = Path(directory) / "settings.json"
            SettingsStore(settings_path)
            self.assertTrue(settings_path.is_file())
            saved = json.loads(settings_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["notes"], "")
            self.assertEqual(saved["permissions"], {
                "microphone": False,
                "files": False,
                "system_control": False,
                "apps_access": False,
            })


if __name__ == "__main__":
    unittest.main()
