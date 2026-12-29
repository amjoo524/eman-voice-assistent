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
    "whatsapp_send": (("send", "bhejo", "bhej", "message", "msg", "بھیجو", "میسج", "भेजो", "संदेश"), ("whatsapp", "message", "msg", "ko", "to", "کو", "میسج", "को", "संदेश")),
    "whatsapp_cancel": (("cancel", "ruko", "roko", "band", "منسوخ", "روکو", "रद्द"), ("message", "msg", "whatsapp", "میسج", "سंदेश")),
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
    adv = match_whatsapp_advanced_intent(text)
    if adv is not None:
        return adv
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
        if name == "whatsapp_send":
            if not set(tokens) & {"send", "bhejo", "bhej", "بھیجو", "भेजो"}:
                continue
            if "cancel" in set(tokens) or "منسوخ" in set(tokens) or "रद्द" in set(tokens):
                continue
            recipient_check, _ = extract_whatsapp_slots(text)
            if not recipient_check and set(tokens) & _GUIDANCE_WORDS:
                continue
        if name == "whatsapp_cancel" and not set(tokens) & {"cancel", "ruko", "roko", "منسوخ", "روکو", "रद्द"}:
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
    elif best_name == "whatsapp_send":
        recipient, msg_body = extract_whatsapp_slots(text)
        slots["to"] = recipient
        slots["message"] = msg_body
    return IntentMatch(best_name, slots, best_score)


def extract_whatsapp_slots(text: str) -> tuple[str, str]:
    """Extract (recipient, message) from English, Urdu, or Roman Urdu WhatsApp commands."""
    clean = re.sub(
        r"^(?:(?:hey|hi|ok|okay)[\s,،:]*)?(?:eman|ایمان|ईमान)?[\s,،:]*",
        "",
        text.strip(),
        flags=re.IGNORECASE,
    )
    clean = clean.rstrip(" .۔!?").strip()

    # Pattern 0 (Urdu script): "<Name> کو [واٹس ایپ] میسج/پیغام بھیجو [کہ <msg>]"
    m_urdu_script = re.match(
        r"^(?P<to>.+?)\s+کو\s+(?:واٹس\s*ایپ\s+)?(?:میسج|پیغام)\s+(?:بھیجو|بھیج\s*دو|بھیج\s*دیں|بھیجیں)\b(?:\s+(?:کہ)\s+(?P<msg>.+))?$",
        clean,
    )
    if m_urdu_script:
        return m_urdu_script.group("to").strip(" ,،.!?"), (m_urdu_script.group("msg") or "").strip()

    # Pattern 1 (Roman Urdu): "<Name> ko [whatsapp] message bhejo/send kar [ke/that <msg>]"
    m_ur = re.match(
        r"^(?P<to>.+?)\s+ko\s+(?:whatsapp\s+)?(?:message|massage|msg)\s+(?:bhejo|bhej\s*do|bhej\s*de|bhej\s*dena|bhej|send\s+kar\s*do|send\s+kar\s*de|send\s+karo|send\s+kar|send)\b(?:\s+(?:ke|k|that)\s+(?P<msg>.+))?$",
        clean,
        flags=re.IGNORECASE,
    )
    if m_ur:
        return m_ur.group("to").strip(" ,.!?"), (m_ur.group("msg") or "").strip()

    # Pattern 2 (English): "send [a] [whatsapp] message to <Name> [saying/that/ke <msg>]"
    m_en = re.match(
        r"^(?:send\s+)?(?:a\s+)?(?:whatsapp\s+)?(?:message|massage|msg)\s+(?:on\s+whatsapp\s+)?to\s+(?P<to>[^:]+?)(?:\s+(?:saying|that|ke|:)\s+(?P<msg>.+))?$",
        clean,
        flags=re.IGNORECASE,
    )
    if m_en:
        return m_en.group("to").strip(" ,.!?"), (m_en.group("msg") or "").strip()

    # Pattern 2b (English): "send <Name> [a] [whatsapp] message [saying/that/: <msg>]"
    m_en2 = re.match(
        r"^send\s+(?P<to>[A-Za-z0-9 _.'-]+?)\s+(?:a\s+)?(?:whatsapp\s+)?(?:message|massage|msg)\b(?:\s+(?:saying|that|ke|:)\s+(?P<msg>.+))?$",
        clean,
        flags=re.IGNORECASE,
    )
    if m_en2:
        return m_en2.group("to").strip(" ,.!?"), (m_en2.group("msg") or "").strip()

    # Pattern 3: "whatsapp <Name> [that/saying/ke/: <msg>]"
    m_wa = re.match(
        r"^(?:send\s+)?whatsapp\s+(?:to\s+)?(?P<to>[^:]+?)(?:\s+(?:saying|that|ke|:)\s+(?P<msg>.+))?$",
        clean,
        flags=re.IGNORECASE,
    )
    if m_wa:
        return m_wa.group("to").strip(" ,.!?"), (m_wa.group("msg") or "").strip()
    return "", ""


def match_whatsapp_advanced_intent(text: str) -> IntentMatch | None:
    """Match Phase 1–4 WhatsApp commands (open chat, unread/read/summarize, groups/files, reminders)."""
    clean = re.sub(
        r"^(?:(?:hey|hi|ok|okay)[\s,،:]*)?(?:eman|ایمان|ईमान)?[\s,،:]*",
        "",
        text.strip(),
        flags=re.IGNORECASE,
    ).rstrip(" .۔!?").strip()
    if not clean:
        return None
    low = clean.lower()

    if low in {"stop reading", "parhna band karo", "reading band karo"}:
        return IntentMatch("whatsapp_stop_reading", {}, 0.98)

    # Phase 4: Reminders
    if re.search(r"\b(?:show|list)\s+(?:my\s+)?whatsapp\s+reminders?\b", low):
        return IntentMatch("whatsapp_reminder_list", {}, 0.96)
    if re.search(r"\bcancel\s+(?:that|the|last|my)?\s*reminder\b", low):
        return IntentMatch("whatsapp_reminder_cancel", {}, 0.96)
    m_rem = re.match(
        r"^remind\s+me\s+(?P<when>.+?)\s+to\s+(?:message|reply\s+to|text|whatsapp)\s+(?P<to>.+)$",
        clean,
        flags=re.IGNORECASE,
    )
    if m_rem:
        return IntentMatch(
            "whatsapp_reminder_add",
            {"when": m_rem.group("when").strip(), "to": m_rem.group("to").strip(), "note": clean},
            0.95,
        )

    # Phase 4: Scheduled message
    m_sched = re.match(
        r"^schedule\s+(?:a\s+)?(?:whatsapp\s+)?message\s+to\s+(?P<to>.+?)\s+(?:at|for|on)\s+(?P<when>.+?)\s+(?:saying|that|:)\s+(?P<msg>.+)$",
        clean,
        flags=re.IGNORECASE,
    )
    if m_sched:
        return IntentMatch(
            "whatsapp_schedule_add",
            {"to": m_sched.group("to").strip(), "when": m_sched.group("when").strip(), "message": m_sched.group("msg").strip()},
            0.95,
        )

    # Phase 2: Unread messages / summary
    if "unread" in low and ("whatsapp" in low or "message" in low or "summarize" in low or "show" in low):
        return IntentMatch(
            "whatsapp_unread",
            {"summarize": "1" if "summar" in low else "0"},
            0.95,
        )

    # Phase 2: Read aloud / latest message / search message / group summary
    if re.match(r"^read\s+(?:the\s+)?latest\s+message\s+aloud$", low):
        return IntentMatch("whatsapp_read", {"to": "", "query": "", "summarize": "0", "read_aloud": "1"}, 0.95)
    m_latest = re.match(
        r"^(?:what\s+was|read|show)\s+(?P<to>.+?)(?:'s|s)?\s+latest\s+message$",
        clean,
        flags=re.IGNORECASE,
    )
    if m_latest:
        return IntentMatch("whatsapp_read", {"to": m_latest.group("to").strip(), "query": "", "summarize": "0", "read_aloud": "0"}, 0.94)
    m_find_msg = re.match(
        r"^find\s+(?:the\s+)?message\s+where\s+(?P<to>.+?)\s+mentioned\s+(?:the\s+)?(?P<query>.+)$",
        clean,
        flags=re.IGNORECASE,
    )
    if m_find_msg:
        return IntentMatch(
            "whatsapp_read",
            {"to": m_find_msg.group("to").strip(), "query": m_find_msg.group("query").strip(), "summarize": "0", "read_aloud": "0"},
            0.95,
        )
    if "messages did i receive today" in low or "today's whatsapp messages" in low:
        return IntentMatch("whatsapp_unread", {"summarize": "1"}, 0.92)
    m_grp_sum = re.match(
        r"^summarize\s+(?:the\s+)?latest\s+messages?\s+in\s+(?:the\s+)?(?P<to>.+)$",
        clean,
        flags=re.IGNORECASE,
    )
    if m_grp_sum:
        target = re.sub(r"\bthis\s+group\b", "", m_grp_sum.group("to"), flags=re.IGNORECASE).strip()
        return IntentMatch("whatsapp_read", {"to": target, "query": "", "summarize": "1", "read_aloud": "0"}, 0.94)
    if low == "who sent the latest message":
        return IntentMatch("whatsapp_read", {"to": "", "query": "", "summarize": "0", "read_aloud": "0"}, 0.92)

    # Phase 3: File & media sharing
    if re.search(r"\bchoose\s+a\s+file\s+to\s+send\b", low):
        return IntentMatch("whatsapp_file", {"to": "", "file": ""}, 0.95)
    m_file = re.match(
        r"^(?:send|share)\s+(?:this\s+|the\s+(?:selected\s+)?)?(?P<file>pdf|image|file|document|.+?)\s+(?:to|with)\s+(?:the\s+)?(?P<to>.+?)(?:\s+on\s+whatsapp)?$",
        clean,
        flags=re.IGNORECASE,
    )
    if m_file and any(tok in low for tok in ("pdf", "image", "file", "document", "report", "whatsapp")):
        # Avoid hijacking normal text messages like "send Ali a message"
        if "message" not in low and "msg" not in low:
            return IntentMatch(
                "whatsapp_file",
                {"to": m_file.group("to").strip(), "file": m_file.group("file").strip()},
                0.91,
            )

    # Phase 1 & 3: Open specific chat or group / Find on WhatsApp (never hijacks "open whatsapp")
    m_open_chat = re.match(
        r"^(?:open\s+(?:the\s+)?(?P<to1>.+?)(?:'s)?\s+(?:chat|group)|find\s+(?P<to2>.+?)\s+on\s+whatsapp)$",
        clean,
        flags=re.IGNORECASE,
    )
    if m_open_chat:
        target = (m_open_chat.group("to1") or m_open_chat.group("to2") or "").strip()
        if target and target.lower() != "whatsapp":
            return IntentMatch("whatsapp_open_chat", {"to": target}, 0.95)

    return None
