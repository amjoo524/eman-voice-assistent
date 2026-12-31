"""Local JSON chat history store and simple language-tag heuristic."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from core.strings_en import tr_key

_ROMAN_URDU_WORDS = frozenset({
    "kya", "hai", "hain", "nahi", "nhi", "karo", "kaise", "kaisa", "kaisi",
    "acha", "theek", "thik", "mujhe", "aap", "tum", "aur", "batao", "chalo",
    "shukriya", "mera", "meri", "tera", "haan", "han", "mein", "kidhar",
    "kyun", "kab", "kaun", "kon", "abhi", "yahan", "wahan", "bohat", "bahut",
})


def detect_language_label(text: str, fallback: str = "English") -> str:
    """Detect a display language tag for chat messages using script & word heuristics."""
    if any("\u0600" <= ch <= "\u06FF" for ch in text):
        return tr_key("lang.name.urdu")
    if any("\u0900" <= ch <= "\u097F" for ch in text):
        return tr_key("lang.name.hindi")

    tokens = set(re.findall(r"[a-zA-Z]+", text.lower()))
    if len(tokens & _ROMAN_URDU_WORDS) >= 1:
        return tr_key("lang.name.roman_urdu")

    return tr_key("lang.name.english") if fallback == "English" else fallback


@dataclass
class ChatMessage:
    """Single persisted chat message."""

    sender: str  # "user" or "eman"
    text: str
    language: str
    is_online: bool
    input_source: str = "typed"


class ChatStore:
    """Loads and saves chat history to chat_history.json safely."""

    def __init__(self, json_path: Path, max_history: int = 200) -> None:
        self._path = json_path
        self._max_history = max_history
        self._messages: list[ChatMessage] = []
        self.load()

    def load(self) -> None:
        """Read chat history from disk, ignoring missing or corrupt files."""
        self._messages = []
        if not self._path.exists():
            return
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            if not isinstance(raw, list):
                return
            for item in raw[-self._max_history :]:
                if isinstance(item, dict) and "sender" in item and "text" in item:
                    self._messages.append(
                        ChatMessage(
                            sender=str(item["sender"]),
                            text=str(item["text"]),
                            language=str(item.get("language", tr_key("lang.name.english"))),
                            is_online=bool(item.get("is_online", False)),
                            input_source=str(item.get("input_source", "typed")),
                        )
                    )
        except (OSError, ValueError, TypeError):
            self._messages = []

    def save(self) -> None:
        """Persist chat history to JSON."""
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            payload = [asdict(m) for m in self._messages[-self._max_history :]]
            self._path.write_text(
                json.dumps(payload, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
        except OSError:
            pass

    @property
    def messages(self) -> list[ChatMessage]:
        return list(self._messages)

    def append(
        self,
        sender: str,
        text: str,
        language: str,
        is_online: bool,
        input_source: str = "typed",
    ) -> ChatMessage:
        msg = ChatMessage(
            sender=sender,
            text=text,
            language=language,
            is_online=is_online,
            input_source=input_source if input_source in {"typed", "voice"} else "typed",
        )
        self._messages.append(msg)
        if len(self._messages) > self._max_history:
            self._messages = self._messages[-self._max_history :]
        self.save()
        return msg

    def clear(self) -> None:
        """Clear persisted chat history without affecting memories or notes."""
        self._messages.clear()
        self.save()

    def recent_context(self, limit: int = 10) -> list[dict[str, str]]:
        """Return the last `limit` unique-turn messages formatted for LLM context."""
        ctx: list[dict[str, str]] = []
        for msg in self._messages[-limit:]:
            role = "user" if msg.sender == "user" else "model"
            text = msg.text.strip()
            if not text:
                continue
            if ctx and ctx[-1]["role"] == role and ctx[-1]["text"] == text:
                continue
            ctx.append({"role": role, "text": text})
        return ctx

    def search(self, query: str, limit: int = 50) -> list[ChatMessage]:
        """Return matching conversation messages (most recent first)."""
        clean = query.strip().casefold()
        if not clean:
            return list(reversed(self._messages[-limit:]))
        tokens = [t for t in clean.split() if t]
        matches: list[ChatMessage] = []
        for msg in reversed(self._messages):
            hay = msg.text.casefold()
            if all(tok in hay for tok in tokens):
                matches.append(msg)
                if len(matches) >= limit:
                    break
        return matches
