"""Persistent application settings backed by Qt::QSettings.

Stores window size/position, selected language, connectivity mode,
hotkey preference and always-on-top preference so the UI resumes
exactly where the user left it across restarts.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPoint, QSize, QSettings


class Settings:
    """Thread-unsafe, single-instance settings wrapper for the Eman desktop app."""

    ORGANIZATION = "Eman"
    APPLICATION = "EmanAssistant"

    # Connectivity modes: Auto (follows real network), Online (force online),
    # Offline (force offline / local-only).
    CONNECTIVITY_MODES = ("Auto", "Online", "Offline")

    # Supported assistant languages: (display name with native script, code).
    LANGUAGES: tuple[tuple[str, str], ...] = (
        ("English", "en"),
        ("हिन्दी (Hindi)", "hi"),
        ("اردو (Urdu)", "ur"),
        ("Roman Urdu", "ru"),
        ("بلتی (Balti)", "balti"),
        ("شینا (Shina)", "shina"),
        ("بروشسکی (Burushaski)", "burushaski"),
    )

    # Supported voice STT providers: "local" (faster-whisper), "cloud" (API), "auto" (fallback).
    STT_PROVIDERS = ("auto", "local", "cloud")
    # Supported TTS engines: "local" (Piper/system), "cloud" (API), "auto" (fallback).
    TTS_ENGINES = ("auto", "local", "cloud")
    # Wake word options.
    WAKE_WORDS = ("Hey Eman", "Eman")

    DEFAULTS: dict[str, Any] = {
        "language": "en",                  # Default: English
        "connectivity": "Auto",            # Auto | Online | Offline
        "hotkey": "Ctrl+Shift+E",          # Global hotkey to expand the Floating Card
        "always_on_top": True,             # Floating card always-on-top preference
        "main_window_size": QSize(1200, 800),
        "main_window_pos": QPoint(100, 100),
        "main_window_maximized": False,
        "floating_card_size": QSize(360, 200),
        "floating_card_pos": QPoint(100, 100),
        "floating_card_always_on_top": True,
        "mini_orb_corner": "BottomRight",  # BottomRight | BottomLeft | TopRight | TopLeft
        "mini_orb_pos": QPoint(0, 0),
        "orb_opacity": 0.95,
        # Voice settings
        "wake_word": "Eman",               # "Hey Eman" | "Eman" | None (disabled)
        "wake_word_enabled": False,        # Wake word listening on/off
        "mic_sensitivity": 0.5,            # 0.0 - 1.0 (energy threshold for wake word / VAD)
        "stt_provider": "auto",            # auto | local | cloud
        "tts_engine": "auto",              # auto | local | cloud
        "tts_voice": "",                   # TTS voice id (empty = system default)
        "tts_rate": 1.0,                   # Speech rate multiplier
        "live_partial_transcript": True,   # Show streaming partial transcripts
    }

    def __init__(self) -> None:
        self._store = QSettings(self.ORGANIZATION, self.APPLICATION)

    # ------------------------------------------------------------------ API
    def value(self, key: str, default: Any = None) -> Any:
        if not self._store.contains(key) and key in self.DEFAULTS:
            return self.DEFAULTS[key]
        return self._store.value(key, default)

    def setValue(self, key: str, value: Any) -> None:
        self._store.setValue(key, value)

    def remove(self, key: str) -> None:
        self._store.remove(key)

    def sync(self) -> None:
        self._store.sync()

    # ----------------------------------------------------------------- typed helpers
    def language(self) -> str:
        return str(self.value("language", self.DEFAULTS["language"]))

    def set_language(self, language: str) -> None:
        self.setValue("language", language)

    def language_names(self) -> list[str]:
        """Return display names for all supported languages."""
        return [name for name, _ in self.LANGUAGES]

    def language_code_for_name(self, name: str) -> str | None:
        """Return the language code for a given display name."""
        for display_name, code in self.LANGUAGES:
            if display_name == name:
                return code
        return None

    def language_name_for_code(self, code: str) -> str:
        """Return the display name for a given language code."""
        for display_name, lang_code in self.LANGUAGES:
            if lang_code == code:
                return display_name
        return code

    def connectivity(self) -> str:
        return str(self.value("connectivity", self.DEFAULTS["connectivity"]))

    def set_connectivity(self, connectivity: str) -> None:
        self.setValue("connectivity", connectivity)

    def effective_connectivity(self, is_online: bool) -> str:
        """Return the effective mode given the stored preference and real
        network state. 'Auto' defers to the actual connection."""
        mode = self.connectivity()
        if mode == "Auto":
            return "Online" if is_online else "Offline"
        return mode

    def hotkey(self) -> str:
        return str(self.value("hotkey", self.DEFAULTS["hotkey"]))

    def set_hotkey(self, hotkey: str) -> None:
        self.setValue("hotkey", hotkey)

    def always_on_top(self) -> bool:
        return bool(self.value("always_on_top", self.DEFAULTS["always_on_top"]))

    def set_always_on_top(self, enabled: bool) -> None:
        self.setValue("always_on_top", enabled)

    def floating_card_always_on_top(self) -> bool:
        return bool(self.value("floating_card_always_on_top", self.DEFAULTS["floating_card_always_on_top"]))

    def set_floating_card_always_on_top(self, enabled: bool) -> None:
        self.setValue("floating_card_always_on_top", enabled)

    def main_window_size(self) -> QSize:
        return self.value("main_window_size", self.DEFAULTS["main_window_size"])

    def set_main_window_size(self, size: QSize) -> None:
        self.setValue("main_window_size", size)

    def main_window_pos(self) -> QPoint:
        return self.value("main_window_pos", self.DEFAULTS["main_window_pos"])

    def set_main_window_pos(self, pos: QPoint) -> None:
        self.setValue("main_window_pos", pos)

    def main_window_maximized(self) -> bool:
        return bool(self.value("main_window_maximized", self.DEFAULTS["main_window_maximized"]))

    def set_main_window_maximized(self, maximized: bool) -> None:
        self.setValue("main_window_maximized", maximized)

    def floating_card_size(self) -> QSize:
        return self.value("floating_card_size", self.DEFAULTS["floating_card_size"])

    def set_floating_card_size(self, size: QSize) -> None:
        self.setValue("floating_card_size", size)

    def floating_card_pos(self) -> QPoint:
        return self.value("floating_card_pos", self.DEFAULTS["floating_card_pos"])

    def set_floating_card_pos(self, pos: QPoint) -> None:
        self.setValue("floating_card_pos", pos)

    def mini_orb_corner(self) -> str:
        return str(self.value("mini_orb_corner", self.DEFAULTS["mini_orb_corner"]))

    def set_mini_orb_corner(self, corner: str) -> None:
        self.setValue("mini_orb_corner", corner)

    def mini_orb_pos(self) -> QPoint:
        return self.value("mini_orb_pos", self.DEFAULTS["mini_orb_pos"])

    def set_mini_orb_pos(self, pos: QPoint) -> None:
        self.setValue("mini_orb_pos", pos)

    def orb_opacity(self) -> float:
        return float(self.value("orb_opacity", self.DEFAULTS["orb_opacity"]))

    def set_orb_opacity(self, opacity: float) -> None:
        self.setValue("orb_opacity", opacity)

    # ------------------------------------------------------------------ voice helpers
    def wake_word(self) -> str | None:
        val = self.value("wake_word", self.DEFAULTS["wake_word"])
        return None if val in (None, "None", "") else str(val)

    def set_wake_word(self, word: str | None) -> None:
        self.setValue("wake_word", word if word else "None")

    def wake_word_enabled(self) -> bool:
        return bool(self.value("wake_word_enabled", self.DEFAULTS["wake_word_enabled"]))

    def set_wake_word_enabled(self, enabled: bool) -> None:
        self.setValue("wake_word_enabled", enabled)

    def mic_sensitivity(self) -> float:
        return float(self.value("mic_sensitivity", self.DEFAULTS["mic_sensitivity"]))

    def set_mic_sensitivity(self, value: float) -> None:
        self.setValue("mic_sensitivity", max(0.0, min(1.0, float(value))))

    def stt_provider(self) -> str:
        return str(self.value("stt_provider", self.DEFAULTS["stt_provider"]))

    def set_stt_provider(self, provider: str) -> None:
        self.setValue("stt_provider", provider)

    def tts_engine(self) -> str:
        return str(self.value("tts_engine", self.DEFAULTS["tts_engine"]))

    def set_tts_engine(self, engine: str) -> None:
        self.setValue("tts_engine", engine)

    def tts_voice(self) -> str:
        return str(self.value("tts_voice", self.DEFAULTS["tts_voice"]))

    def set_tts_voice(self, voice: str) -> None:
        self.setValue("tts_voice", voice)

    def tts_rate(self) -> float:
        return float(self.value("tts_rate", self.DEFAULTS["tts_rate"]))

    def set_tts_rate(self, rate: float) -> None:
        self.setValue("tts_rate", rate)

    def live_partial_transcript(self) -> bool:
        return bool(self.value("live_partial_transcript", self.DEFAULTS["live_partial_transcript"]))

    def set_live_partial_transcript(self, enabled: bool) -> None:
        self.setValue("live_partial_transcript", enabled)
