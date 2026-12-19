"""Small local command matcher with script normalization and ambiguity checks."""

from __future__ import annotations

import difflib
from functools import lru_cache
import re
import unicodedata
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class IntentMatch:
    intent: str
    slots: dict[str, str]
    confidence: float


_INTENT_GROUPS: dict[str, tuple[tuple[str, ...], ...]] = {
    "volume_down": (("lower", "decrease", "reduce", "down", "kam", "kum", "ghatao", "ghata", "کم", "گھٹاؤ", "कम", "घटाओ"), ("volume", "awaz", "awaaz", "آواز", "आवाज़", "sound")),
    "volume_up": (("raise", "increase", "up", "barhao", "barha", "barhao", "tez", "بڑھاؤ", "بڑھا", "بڑھاؤ", "बढ़ाओ", "बढ़ा"), ("volume", "awaz", "awaaz", "آواز", "आवाज़", "sound")),
    "mute_toggle": (("mute", "خاموش", "म्यूट"),),
    "play_music": (("play", "start", "chalao", "chala", "چلاؤ", "چلاو", "चलाओ", "चलाओ", "bajao", "بجاؤ", "बजाओ"), ("song", "music", "gaana", "gana", "گانا", "گانے", "गाना", "गीत")),
    "open_app": (("open", "launch", "kholo", "khol", "کھولو", "کھول", "खोलो", "खोल"),),
    "time_now": (("time", "waqt", "baje", "وقت", "بجے", "समय", "बजे"),),
    "date_today": (("date", "tareekh", "tarikh", "تاریخ", "तारीख"), ("today", "aaj", "aj", "آج", "आज")),
    "system_status": (("cpu", "ram", "memory", "processor", "سی پی یو", "میموری", "सीपीयू", "मेमोरी"), ("usage", "status", "use", "used", "حال", "استعمال", "استعمال", "उपयोग", "स्थिति", "हो")),
    "show_tasks": (("task", "tasks", "todo", "kaam", "کام", "کاموں", "काम", "कार्य"),),
    "remember_note": (("remember", "yaad", "یاد", "याद"),),
    "delete_folder_demo": (("delete", "remove", "erase", "hatao", "mitao", "مٹاؤ", "حذف", "हटाओ", "मिटाओ"), ("file", "folder", "report", "document", "file", "فائل", "فولڈر", "فائل", "फ़ाइल", "फ़ोल्डर")),
    "power_command": (("shutdown", "shut", "restart", "reboot", "بند", "بندکرو", "शटडाउन", "रीस्टार्ट"),),
}

_INTENT_GROUPS["system_status"] = (("cpu", "ram", "memory", "processor", "system", "computer"), ("usage", "status", "use", "used"))

_GUIDANCE_WORDS = frozenset({
    "what", "does", "mean", "meaning", "about", "explain", "tell", "teach", "learn", "how",
    "kya", "hota", "hai", "batao", "sikhao", "sikhayo", "bare", "baare", "mein", "matlab",
    "کیا", "ہوتا", "ہے", "بتاؤ", "سکھاؤ", "بارے", "میں", "مطلب",
    "क्या", "होता", "है", "बताओ", "सिखाओ", "मतलब",
})

_WAKE_PREFIXES = (
    "hey eman", "eman", "ایمان", "اے ایمان", "ईमान", "हे ईमान",
)


@lru_cache(maxsize=2048)
def normalize_text(text: str) -> str:
    """Normalize Latin, Arabic-script, and Devanagari command text."""
    value = unicodedata.normalize("NFKC", text).casefold()
    decomposed = unicodedata.normalize("NFD", value)
    kept: list[str] = []
    for ch in decomposed:
        if unicodedata.combining(ch):
            previous = kept[-1] if kept else ""
            # Preserve Devanagari vowel signs and nukta; remove Arabic and Latin marks.
            if "\u0900" <= previous <= "\u097f":
                kept.append(ch)
            continue
        kept.append(ch)
    value = "".join(kept)
    value = value.translate(str.maketrans({"آ": "ا", "أ": "ا", "إ": "ا", "ي": "ی", "ى": "ی", "ک": "ک", "ك": "ک", "ھ": "ہ", "ه": "ہ", "ۀ": "ہ"}))
    value = re.sub(r"^[\s,،۔.!?;:]+", "", value)
    for prefix in _WAKE_PREFIXES:
        if value == prefix:
            return ""
        if value.startswith(prefix + " ") or value.startswith(prefix + ","):
            value = value[len(prefix):].lstrip(" ,،۔")
            break
    value = re.sub(r"[^\w\u0900-\u097f]+", " ", value, flags=re.UNICODE)
    words = value.split()
    words = ["show" if word in {"dikhao", "دکھاؤ", "दिखाओ"} else word for word in words]
    local_aliases = {
        "\u062a\u06cc\u0632": "tez", "\u0924\u0947\u091c\u093c": "tez",
        "\u0627\u0633\u062a\u0639\u0645\u0627\u0644": "usage", "\u0909\u092a\u092f\u094b\u0917": "usage",
    }
    words = [local_aliases.get(word, word) for word in words]
    return " ".join(words)


def _group_score(tokens: list[str], choices: tuple[str, ...]) -> float:
    if not tokens:
        return 0.0
    best = 0.0
    for token in tokens:
        normalized_token = normalize_text(token)
        for choice in choices:
            normalized_choice = normalize_text(choice)
            if normalized_token == normalized_choice:
                return 1.0
            if normalized_token.isascii() == normalized_choice.isascii():
                best = max(best, difflib.SequenceMatcher(None, normalized_token, normalized_choice).ratio())
    return best if best >= 0.84 else 0.0


def detect_script_language(text: str) -> str:
    if any("\u0600" <= ch <= "\u06ff" for ch in text):
        return "urdu"
    if any("\u0900" <= ch <= "\u097f" for ch in text):
        return "hindi"
    roman_urdu = {"kya", "hai", "hain", "karo", "awaz", "awaaz", "gaana", "gana", "kholo", "mein", "kaam", "baje"}
    return "roman_urdu" if set(normalize_text(text).split()) & roman_urdu else "english"


def match_intent(text: str, config: dict[str, Any] | None = None) -> IntentMatch | None:
    """Return an unambiguous local intent at/above the configured threshold."""
    if config is not None and not config.get("enabled", True):
        return None
    tokens = normalize_text(text).split()
    # Keep original script spellings too: several Urdu/Hindi variants are useful
    # in guard-word lists even when canonical normalization folds their letters.
    tokens.extend(re.findall(r"[\w\u0600-\u06ff\u0900-\u097f]+", unicodedata.normalize("NFKC", text).casefold()))
    if not tokens:
        return None
    threshold = 0.75
    if config is not None:
        try:
            threshold = float(config.get("confidence_threshold", threshold))
        except (TypeError, ValueError):
            pass

    scores: list[tuple[str, float]] = []
    for name, groups in _INTENT_GROUPS.items():
        group_scores = [_group_score(tokens, group) for group in groups]
        if name == "play_music" and group_scores[0] > 0 and group_scores[1] == 0:
            fillers = {"play", "start", "a", "the", "song", "music", "something", "koi", "gaana", "gana", "mere", "system", "se"}
            if len([token for token in tokens if token not in fillers]) >= 1:
                group_scores[1] = 0.9  # a song title after a play verb is the requested object
        if any(score == 0.0 for score in group_scores):
            continue
        if name in {"delete_folder_demo", "power_command"} and set(tokens) & _GUIDANCE_WORDS:
            continue
        if name == "mute_toggle" and set(tokens) & _GUIDANCE_WORDS:
            continue
        if name == "power_command" and len(tokens) > 1 and not set(tokens) & {"pc", "computer", "system", "shutdown", "shut", "restart", "reboot", "down", "بند", "शटडाउन", "रीस्टार्ट"}:
            continue
        if name == "show_tasks" and not set(tokens) & {"show", "today", "today's", "todays", "what", "my", "mere", "meri", "aaj", "آج", "आज", "dikhao", "دکھاؤ", "दिखाओ", "kya", "کیا", "क्या"}:
            continue
        if name == "remember_note" and not set(tokens) & {"that", "ke", "k", "rakho", "رکھو", "कि", "رکھو", "रखो"}:
            continue
        if name == "date_today" and not set(tokens) & {"today", "aaj", "aj", "آج", "آج", "आज"}:
            continue
        if name == "time_now" and not set(tokens) & {"what", "is", "time", "abhi", "kitne", "baje", "waqt", "کیا", "ابھی", "کتنے", "وقت", "بجے", "अभी", "कितने", "बजे", "समय", "क्या"}:
            continue
        if name == "delete_folder_demo" and not set(tokens) & {"delete", "remove", "erase", "hatao", "mitao", "مٹاؤ", "حذف", "हटाओ", "मिटाओ"}:
            continue
        if name == "system_status" and not set(tokens) & {"show", "what", "how", "kitna", "kitni", "usage", "status", "حال", "استعمال", "کتنا", "کتنی", "दिखाओ", "उपयोग", "स्थिति", "कितना", "कितनी"}:
            continue
        if name == "open_app":
            app_aliases = config.get("apps", {}) if config else {}
            folder_aliases = config.get("folders", {}) if config else {}
            known = [alias for aliases in (*app_aliases.values(), *folder_aliases.values()) for alias in aliases]
            normalized_aliases = [normalize_text(alias).split() for alias in known]
            known_target = any(alias and any(tokens[i:i + len(alias)] == alias for i in range(len(tokens) - len(alias) + 1)) for alias in normalized_aliases)
            if not known_target and not (tokens[0] == "open" and not set(tokens) & _GUIDANCE_WORDS):
                continue
        scores.append((name, sum(group_scores) / len(group_scores)))

    if not scores:
        normalized_tokens = normalize_text(text).split()
        # Explicit one-word mute is a conventional command; reject explanatory phrasing.
        if normalized_tokens == ["mute"]:
            return IntentMatch("mute_toggle", {}, 1.0)
        if normalized_tokens in (["gaana"], ["gana"], ["گانا"], ["गाना"]):
            return IntentMatch("play_music", {"query": ""}, 1.0)
        return None
    scores.sort(key=lambda item: item[1], reverse=True)
    best_name, best_score = scores[0]
    if best_score < threshold or (len(scores) > 1 and best_score - scores[1][1] < 0.1):
        return None

    slots: dict[str, str] = {}
    if best_name == "open_app":
        slots["target"] = " ".join(tokens)
    elif best_name == "play_music":
        music_terms = {"song", "music", "gaana", "gana", "گانا", "گانے", "गाना", "गीत", "play", "start", "chalao", "chala", "چلاؤ", "چلاو", "चलाओ", "bajao", "بجاؤ", "बजाओ", "a", "the", "koi", "mere", "system", "se"}
        slots["query"] = " ".join(token for token in tokens if token not in music_terms)
    elif best_name == "delete_folder_demo":
        slots["target"] = " ".join(tokens)
    elif best_name == "power_command":
        slots["action"] = "restart" if set(tokens) & {"restart", "reboot", "ریسٹارٹ", "रीस्टार्ट"} else "shutdown"
    elif best_name == "volume_down":
        slots["steps"] = "10" if set(tokens) & {"a", "lot", "bohat", "bahut", "بہت", "बहुत"} else "2" if set(tokens) & {"little", "thora", "thoda", "تھوڑا", "تھوڑا", "थोड़ा", "थोड़ा"} else "5"
    elif best_name == "volume_up":
        slots["steps"] = "10" if set(tokens) & {"a", "lot", "bohat", "bahut", "بہت", "बहुत"} else "2" if set(tokens) & {"little", "thora", "thoda", "تھوڑا", "थोड़ा"} else "5"
    return IntentMatch(best_name, slots, best_score)
