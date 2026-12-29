"""JSON-backed shared settings store with Qt signals."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal

from core.state_machine import AssistantMode
from core.strings_en import LANGUAGES


class SettingsStore(QObject):
    """Shared reactive state for language, mode, permissions, notes, and window state."""

    language_changed = Signal(str)  # language code (e.g. "en")
    auto_detect_changed = Signal(bool)
    mode_changed = Signal(object)  # AssistantMode
    hologram_mode_changed = Signal(bool)
    center_display_changed = Signal(str)
    permission_changed = Signal(str, bool)
    memory_enabled_changed = Signal(bool)
    voice_settings_changed = Signal()

    def __init__(self, json_path: Path, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._path = json_path
        self._data: dict[str, Any] = self._defaults()
        self.load()

    @staticmethod
    def _defaults() -> dict[str, Any]:
        return {
            "language": "en",
            "auto_detect_language": True,
            "mode": AssistantMode.OFFLINE.value,
            "hologram_mode": True,
            "center_display": "portrait",
            "notes": "",
            "memory_enabled": True,
            "whatsapp_confirm_before_send": True,
            "permissions": {
                "microphone": False,
                "files": False,
                "system_control": False,
                "apps_access": False,
            },
            "main_window": {},
            "mini_widget": {"collapsed": False},
            "voice": {
                "mic_device": None,
                "speech_language": "en",
                "noise_threshold": 0.015,
                "hands_free": False,
                "wake_sensitivity": 0.65,
                "hands_free_muted": False,
                "voice_replies": None,
                "tts_volume": 0.85,
                "voice_id_en": "",
                "voice_id_ur": "",
            },
        }

    def load(self) -> None:
        """Load settings from JSON, falling back safely to defaults on error."""
        defaults = self._defaults()
        if not self._path.exists():
            example_path = Path(__file__).resolve().parent.parent / "settings.example.json"
            try:
                raw = json.loads(example_path.read_text(encoding="utf-8"))
                self._data = self._merge_settings(defaults, raw)
                self.save()
            except (OSError, ValueError, TypeError):
                self._data = defaults
            return
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            self._data = self._merge_settings(defaults, raw)
        except (OSError, ValueError, TypeError):
            self._data = defaults

    @staticmethod
    def _merge_settings(defaults: dict[str, Any], raw: Any) -> dict[str, Any]:
        if not isinstance(raw, dict):
            return defaults
        merged = defaults.copy()
        merged.update({k: v for k, v in raw.items() if k in defaults})
        if isinstance(raw.get("permissions"), dict):
            perms = defaults["permissions"].copy()
            perms.update({k: bool(v) for k, v in raw["permissions"].items() if k in perms})
            merged["permissions"] = perms
        return merged

    def save(self) -> None:
        """Persist current settings to JSON."""
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(
                json.dumps(self._data, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
        except OSError:
            pass

    # ------------------------------------------------------------------
    # Properties & Mutators
    # ------------------------------------------------------------------

    @property
    def language_code(self) -> str:
        code = str(self._data.get("language", "en"))
        valid = {lang.code for lang in LANGUAGES}
        return code if code in valid else "en"

    @property
    def language_label(self) -> str:
        code = self.language_code
        for lang in LANGUAGES:
            if lang.code == code:
                return lang.native_label
        return "English"

    def set_language(self, code: str) -> None:
        if code == self.language_code:
            return
        self._data["language"] = code
        self.save()
        self.language_changed.emit(code)

    @property
    def auto_detect_language(self) -> bool:
        return bool(self._data.get("auto_detect_language", True))

    def set_auto_detect_language(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self.auto_detect_language:
            return
        self._data["auto_detect_language"] = enabled
        self.save()
        self.auto_detect_changed.emit(enabled)

    @property
    def mode(self) -> AssistantMode:
        raw = str(self._data.get("mode", AssistantMode.OFFLINE.value))
        try:
            return AssistantMode(raw)
        except ValueError:
            return AssistantMode.OFFLINE

    @property
    def is_effective_online(self) -> bool:
        """Resolve Auto/Online/Offline to an effective online boolean."""
        m = self.mode
        return m == AssistantMode.ONLINE

    def set_mode(self, mode: AssistantMode) -> None:
        if mode == self.mode:
            return
        self._data["mode"] = mode.value
        self.save()
        self.mode_changed.emit(mode)

    @property
    def hologram_mode(self) -> bool:
        return bool(self._data.get("hologram_mode", True))

    def set_hologram_mode(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self.hologram_mode:
            return
        self._data["hologram_mode"] = enabled
        self.save()
        self.hologram_mode_changed.emit(enabled)

    @property
    def center_display(self) -> str:
        value = str(self._data.get("center_display", "portrait"))
        return value if value in {"portrait", "particles"} else "portrait"

    def set_center_display(self, value: str) -> None:
        value = value if value in {"portrait", "particles"} else "portrait"
        if value == self.center_display:
            return
        self._data["center_display"] = value
        self.save()
        self.center_display_changed.emit(value)

    def get_permission(self, key: str) -> bool:
        perms = self._data.get("permissions", {})
        return bool(perms.get(key, True))

    def set_permission(self, key: str, enabled: bool) -> None:
        perms = self._data.setdefault("permissions", {})
        enabled = bool(enabled)
        if perms.get(key) == enabled:
            return
        perms[key] = enabled
        self.save()
        self.permission_changed.emit(key, enabled)

    @property
    def memory_enabled(self) -> bool:
        return bool(self._data.get("memory_enabled", True))

    def set_memory_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self.memory_enabled:
            return
        self._data["memory_enabled"] = enabled
        self.save()
        self.memory_enabled_changed.emit(enabled)

    @property
    def whatsapp_confirm_before_send(self) -> bool:
        return bool(self._data.get("whatsapp_confirm_before_send", True))

    def set_whatsapp_confirm_before_send(self, enabled: bool) -> None:
        self._data["whatsapp_confirm_before_send"] = bool(enabled)
        self.save()

    @property
    def notes(self) -> str:
        return str(self._data.get("notes", ""))

    def set_notes(self, text: str) -> None:
        if text == self.notes:
            return
        self._data["notes"] = text
        self.save()

    @property
    def mini_widget_state(self) -> dict[str, Any]:
        val = self._data.get("mini_widget", {})
        return dict(val) if isinstance(val, dict) else {}

    def set_mini_widget_state(self, state: dict[str, Any]) -> None:
        self._data["mini_widget"] = state
        self.save()

    @property
    def mic_device(self) -> int | None:
        voice = self._data.get("voice", {})
        val = voice.get("mic_device") if isinstance(voice, dict) else None
        return int(val) if isinstance(val, int) else None

    def set_mic_device(self, device_index: int | None) -> None:
        voice = self._data.setdefault("voice", {})
        if voice.get("mic_device") == device_index:
            return
        voice["mic_device"] = device_index
        self.save()
        self.voice_settings_changed.emit()

    @property
    def speech_language(self) -> str:
        voice = self._data.get("voice", {})
        val = voice.get("speech_language", self.language_code) if isinstance(voice, dict) else self.language_code
        return str(val or self.language_code)

    def set_speech_language(self, code: str) -> None:
        voice = self._data.setdefault("voice", {})
        if voice.get("speech_language") == code:
            return
        voice["speech_language"] = code
        self.save()
        self.voice_settings_changed.emit()

    @property
    def noise_threshold(self) -> float:
        voice = self._data.get("voice", {})
        val = voice.get("noise_threshold", 0.015) if isinstance(voice, dict) else 0.015
        try:
            return max(0.004, min(0.08, float(val)))
        except (TypeError, ValueError):
            return 0.015

    def set_noise_threshold(self, threshold: float) -> None:
        clamped = max(0.004, min(0.08, float(threshold)))
        voice = self._data.setdefault("voice", {})
        if voice.get("noise_threshold") == clamped:
            return
        voice["noise_threshold"] = clamped
        self.save()
        self.voice_settings_changed.emit()

    @property
    def hands_free(self) -> bool:
        voice = self._data.get("voice", {})
        return bool(voice.get("hands_free", False)) if isinstance(voice, dict) else False

    def set_hands_free(self, enabled: bool) -> None:
        enabled = bool(enabled)
        voice = self._data.setdefault("voice", {})
        if voice.get("hands_free") == enabled:
            return
        voice["hands_free"] = enabled
        self.save()
        self.voice_settings_changed.emit()

    @property
    def wake_sensitivity(self) -> float:
        voice = self._data.get("voice", {})
        val = voice.get("wake_sensitivity", 0.65) if isinstance(voice, dict) else 0.65
        try:
            return max(0.1, min(1.0, float(val)))
        except (TypeError, ValueError):
            return 0.65

    def set_wake_sensitivity(self, value: float) -> None:
        clamped = max(0.1, min(1.0, float(value)))
        voice = self._data.setdefault("voice", {})
        if voice.get("wake_sensitivity") == clamped:
            return
        voice["wake_sensitivity"] = clamped
        self.save()
        self.voice_settings_changed.emit()

    @property
    def hands_free_muted(self) -> bool:
        voice = self._data.get("voice", {})
        return bool(voice.get("hands_free_muted", False)) if isinstance(voice, dict) else False

    def set_hands_free_muted(self, muted: bool) -> None:
        muted = bool(muted)
        voice = self._data.setdefault("voice", {})
        if voice.get("hands_free_muted") == muted:
            return
        voice["hands_free_muted"] = muted
        self.save()
        self.voice_settings_changed.emit()

    def get_voice_replies(self, has_api_key: bool) -> bool:
        """Default ON if an ElevenLabs key exists, unless user explicitly toggled it."""
        voice = self._data.get("voice", {})
        val = voice.get("voice_replies") if isinstance(voice, dict) else None
        if val is None:
            return bool(has_api_key)
        return bool(val)

    def set_voice_replies(self, enabled: bool) -> None:
        enabled = bool(enabled)
        voice = self._data.setdefault("voice", {})
        if voice.get("voice_replies") == enabled:
            return
        voice["voice_replies"] = enabled
        self.save()
        self.voice_settings_changed.emit()

    @property
    def tts_volume(self) -> float:
        voice = self._data.get("voice", {})
        val = voice.get("tts_volume", 0.85) if isinstance(voice, dict) else 0.85
        try:
            return max(0.0, min(1.0, float(val)))
        except (TypeError, ValueError):
            return 0.85

    def set_tts_volume(self, volume: float) -> None:
        clamped = max(0.0, min(1.0, float(volume)))
        voice = self._data.setdefault("voice", {})
        if voice.get("tts_volume") == clamped:
            return
        voice["tts_volume"] = clamped
        self.save()
        self.voice_settings_changed.emit()

    @property
    def voice_id_en(self) -> str:
        voice = self._data.get("voice", {})
        return str(voice.get("voice_id_en", "") or "") if isinstance(voice, dict) else ""

    def set_voice_id_en(self, voice_id: str) -> None:
        voice = self._data.setdefault("voice", {})
        if voice.get("voice_id_en") == voice_id:
            return
        voice["voice_id_en"] = voice_id
        self.save()
        self.voice_settings_changed.emit()

    @property
    def voice_id_ur(self) -> str:
        voice = self._data.get("voice", {})
        return str(voice.get("voice_id_ur", "") or "") if isinstance(voice, dict) else ""

    def set_voice_id_ur(self, voice_id: str) -> None:
        voice = self._data.setdefault("voice", {})
        if voice.get("voice_id_ur") == voice_id:
            return
        voice["voice_id_ur"] = voice_id
        self.save()
        self.voice_settings_changed.emit()
