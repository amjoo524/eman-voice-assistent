from __future__ import annotations

import os
import socket
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from core.actions import ActionRouter
from core.intents import match_intent, normalize_text


CONFIG = Path(__file__).resolve().parents[1] / "config" / "local_commands.json"
import json

LOCAL_CONFIG = json.loads(CONFIG.read_text(encoding="utf-8"))


class _Store:
    notes = "Project is 60 percent complete. Next task: finish the interface."

    def get_permission(self, _name: str) -> bool:
        return True


POSITIVES = {
    "english": [
        "turn the volume down", "lower the volume", "decrease volume", "volume down a little",
        "turn the volume up", "volume up a little", "raise the volume", "mute", "mute the sound",
        "play a song", "play music", "play jazz", "open notepad", "open calculator", "open paint",
        "open file explorer", "what time is it", "tell me the time", "what is today's date",
        "show today's tasks", "show cpu usage", "show system status", "remember that the build is Friday",
        "delete file report.txt", "delete folder demo", "shutdown", "restart pc", "open downloads folder",
    ],
    "roman_urdu": [
        "volume kam karo", "awaaz thori kam kar do", "awaz kum kro", "volume down kar do",
        "awaz barhao", "awaz tez karo", "volume up karo", "mute kar do", "koi gaana chalao",
        "gaana chalao", "song play", "notepad kholo", "calculator kholo", "music folder kholo",
        "abhi kitne baje hain", "waqt kya hua hai", "aaj ki tareekh kya hai", "aaj ke tasks dikhao",
        "cpu kitna use ho raha hai", "system status dikhao", "yaad rakho ke project kal complete karna hai",
        "delete file report", "shutdown", "open downloads", "paint kholo", "play the song jazz",
        "aaj ke kaam dikhao", "kitne baje hain abhi",
    ],
    "urdu": [
        "آواز کم کرو", "آواز تھوڑی کم کرو", "آواز بڑھاؤ", "آواز تیز کرو", "mute کر دو",
        "گانا چلاؤ", "ایک گانا چلاؤ", "نوٹ پیڈ کھولو", "کیلکولیٹر کھولو", "پینٹ کھولو",
        "فائل ایکسپلورر کھولو", "ابھی کتنے بجے ہیں", "وقت کیا ہوا ہے", "آج کی تاریخ کیا ہے",
        "آج کے کام دکھاؤ", "cpu کا استعمال کتنا ہے", "یاد رکھو کہ پروجیکٹ جمعہ کو مکمل ہوگا",
        "فائل delete report", "shutdown", "ڈاؤن لوڈز کھولو", "موسیقی چلاؤ", "volume کم کرو",
        "volume بڑھاؤ", "ابھی وقت کیا ہے", "آج کے tasks دکھاؤ", "آواز کم کر دو", "نوٹ بک کھولو",
        "گانے چلاؤ", "restart pc",
    ],
    "hindi": [
        "आवाज़ कम करो", "आवाज़ थोड़ी कम करो", "आवाज़ बढ़ाओ", "आवाज़ तेज़ करो", "म्यूट करो",
        "गाना चलाओ", "एक गाना चलाओ", "नोटपैड खोलो", "कैलकुलेटर खोलो", "पेंट खोलो",
        "फ़ाइल एक्सप्लोरर खोलो", "अभी कितने बजे हैं", "समय क्या हुआ है", "आज की तारीख क्या है",
        "आज के काम दिखाओ", "cpu का उपयोग कितना है", "याद रखो कि प्रोजेक्ट शुक्रवार को पूरा होगा",
        "फ़ाइल delete report", "shutdown", "डाउनलोड खोलो", "संगीत चलाओ", "volume कम करो",
        "volume बढ़ाओ", "अभी समय क्या है", "आज के tasks दिखाओ", "आवाज़ कम कर दो", "नोटबुक खोलो",
        "गीत चलाओ", "restart pc",
    ],
}

NEGATIVES = (
    "volume kya hota hai",
    "mujhe volume ke baare mein batao",
    "kal main notepad par likh raha tha",
    "what is a music player",
    "I want to open a discussion about the project",
    "delete ke baare mein batao",
    "what does delete mean",
    "mujhe file delete karna sikhao",
    "shutdown kya hota hai",
)


class IntentTests(unittest.TestCase):
    def test_supported_phrases_match_and_report_per_phrase_time(self) -> None:
        count = 0
        passed = 0
        for language, phrases in POSITIVES.items():
            for phrase in phrases:
                started = time.perf_counter()
                match = match_intent(phrase, LOCAL_CONFIG)
                elapsed_ms = (time.perf_counter() - started) * 1000
                with self.subTest(language=language, phrase=phrase):
                    self.assertIsNotNone(match)
                passed += match is not None
                printable = phrase if language in {"english", "roman_urdu"} else phrase.encode("unicode_escape").decode("ascii")
                print(f"intent timing [{language}] {printable!r}: {elapsed_ms:.3f} ms")
                count += 1
        self.assertGreaterEqual(count, 60)
        print(f"intent phrase counts: total={count} pass={passed} fail={count - passed}")

    def test_explanatory_and_tutorial_phrases_do_not_match(self) -> None:
        for phrase in NEGATIVES:
            with self.subTest(phrase=phrase):
                self.assertIsNone(match_intent(phrase, LOCAL_CONFIG))

    def test_requested_destructive_negatives_do_not_open_confirmation(self) -> None:
        router = ActionRouter(_Store())
        for phrase in NEGATIVES[-4:]:
            with self.subTest(phrase=phrase):
                result = router.handle(phrase)
                self.assertFalse(result.handled)
                self.assertIsNone(result.confirm_callback)

    def test_unlisted_app_is_rejected_and_discussion_is_not_a_command(self) -> None:
        router = ActionRouter(_Store())
        unknown = router.handle("open unknown superapp")
        self.assertTrue(unknown.handled)
        self.assertTrue(unknown.is_error)
        self.assertIn("not in the local app list", unknown.reply)
        discussion = router.handle("I want to open a discussion about the project")
        self.assertFalse(discussion.handled)
        model_target = router.execute_tag("OPEN_APP", {"target": "C:\\Users\\Public\\payload.exe"})
        self.assertTrue(model_target.handled)
        self.assertTrue(model_target.is_error)

    def test_safety_flags_leave_confirmation_but_disable_side_effects_by_default(self) -> None:
        router = ActionRouter(_Store())
        delete = router.handle("delete file report.txt")
        power = router.handle("shutdown")
        self.assertTrue(delete.handled and delete.confirm_callback)
        self.assertTrue(power.handled and power.confirm_callback)
        expected = "Demo mode: nothing was changed. Enable it in config/local_commands.json."
        self.assertEqual(delete.confirm_callback(), expected)
        self.assertEqual(power.confirm_callback(), expected)

    def test_explicit_safety_flags_preserve_existing_callbacks(self) -> None:
        router = ActionRouter(_Store())
        router.config["allow_real_delete"] = True
        router.config["allow_power_commands"] = True
        with patch.object(router, "_delete_user_item", return_value="legacy delete") as delete_fn:
            delete = router.handle("delete file report.txt")
            self.assertEqual(delete.confirm_callback(), "legacy delete")
            delete_fn.assert_called_once_with("report.txt")
        with patch.object(router, "_run_power", return_value="legacy power") as power_fn:
            power = router.handle("restart pc")
            self.assertEqual(power.confirm_callback(), "legacy power")
            power_fn.assert_called_once_with("/r", "Restart computer")

    def test_dry_run_routes_without_network_or_platform_actions(self) -> None:
        router = ActionRouter(_Store())
        with patch.dict(os.environ, {"EMAN_ACTIONS_DRY_RUN": "1"}), \
             patch.object(socket, "create_connection", side_effect=AssertionError("network call")), \
             patch.object(socket, "socket", side_effect=AssertionError("network call")), \
             patch.object(router, "_adjust_volume", wraps=router._adjust_volume) as volume, \
             patch("core.actions.subprocess.Popen", side_effect=AssertionError("process launch")), \
             patch("core.actions.os.startfile", create=True, side_effect=AssertionError("file launch")):
            result = router.handle("volume kam karo")
            self.assertTrue(result.handled)
            self.assertIn("Dry-run", result.reply)
            volume.assert_called_once()
            for phrase in ("open notepad", "play a song", "open music folder"):
                action_result = router.handle(phrase)
                self.assertTrue(action_result.handled)
                self.assertIn("Dry-run", action_result.reply)

    def test_normalization_and_threshold(self) -> None:
        self.assertEqual(normalize_text("Hey Eman, آواز کَم کرو!"), "اواز کم کرو")
        self.assertEqual(normalize_text("\u064a\u0643\u06be"), "\u06cc\u06a9\u06c1")
        self.assertIn("\u093c", normalize_text("\u0906\u0935\u093e\u091c\u093c"))
        self.assertIsNone(match_intent("volume down and play music", LOCAL_CONFIG))
        self.assertIsNone(match_intent("volume down", {**LOCAL_CONFIG, "confidence_threshold": 1.1}))


if __name__ == "__main__":
    unittest.main()
