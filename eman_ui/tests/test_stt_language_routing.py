from __future__ import annotations

import unittest

from core.voice_stt import whisper_language_for


class SpeechLanguageRoutingTests(unittest.TestCase):
    def test_supported_languages_route_explicitly(self) -> None:
        self.assertEqual(whisper_language_for("en"), "en")
        self.assertEqual(whisper_language_for("ur"), "ur")
        self.assertEqual(whisper_language_for("hi"), "hi")

    def test_roman_urdu_is_recognized_as_spoken_urdu(self) -> None:
        self.assertEqual(whisper_language_for("ur-Latn"), "ur")

    def test_missing_selection_defaults_to_english(self) -> None:
        self.assertEqual(whisper_language_for(None), "en")
        self.assertEqual(whisper_language_for(""), "en")

    def test_auto_remains_an_explicit_option(self) -> None:
        self.assertIsNone(whisper_language_for("auto"))


if __name__ == "__main__":
    unittest.main()
