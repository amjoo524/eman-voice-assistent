"""English localization strings and translation helper for Eman."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class LanguageOption:
    """Metadata for a supported display/speech language."""

    code: str
    native_label: str
    is_rtl: bool = False


# Exact language labels as shown in the Settings reference image.
LANGUAGES: tuple[LanguageOption, ...] = (
    LanguageOption(code="bft", native_label="بلتی (Balti)", is_rtl=True),
    LanguageOption(code="scl", native_label="شینا (Shina)", is_rtl=True),
    LanguageOption(code="bsk", native_label="بروشسکی (Burushaski)", is_rtl=True),
    LanguageOption(code="ur", native_label="اردو (Urdu)", is_rtl=True),
    LanguageOption(code="en", native_label="English", is_rtl=False),
    LanguageOption(code="ur-Latn", native_label="Roman Urdu", is_rtl=False),
    LanguageOption(code="hi", native_label="हिन्दी (Hindi)", is_rtl=False),
)


STRINGS_EN: dict[str, str] = {
    # App identity & title bar
    "app.name": "Eman",
    "app.subtitle": "Your Personal AI Companion",
    "app.product_title": "Eman AI Assistant",
    "titlebar.view.hologram": "Hologram",
    "titlebar.view.simple": "Simple",
    "titlebar.gear.settings": "Settings",
    "titlebar.gear.floating": "Floating",
    "titlebar.minimize": "Minimize",
    "titlebar.maximize": "Maximize",
    "titlebar.close": "Close",

    # Connection / mode status chip
    "mode.chip.offline": "Offline · This computer only",
    "mode.chip.online": "Online · Internet connected",
    "mode.chip.auto_online": "Online",
    "mode.chip.auto_offline": "Offline (no internet)",
    "mode.auto": "Auto",
    "mode.online": "Online",
    "mode.offline": "Offline",
    "mode.dropdown.online": "Always online",
    "mode.dropdown.offline": "Always offline",
    "mode.auto.caption": "Best choice",
    "mode.online.caption": "Use internet",
    "mode.offline.caption": "No internet",

    # Assistant states
    "status.ready": "Ready",
    "status.listening": "Listening",
    "status.thinking": "Thinking",
    "status.speaking": "Speaking",
    "status.error": "Error",
    "status.ready.pill": "Ready",
    "status.listening.pill": "Listening...",
    "status.thinking.pill": "Thinking...",
    "status.speaking.pill": "Speaking...",
    "status.error.pill": "Error",

    # Left navigation nodes
    "nav.memory": "Memory",
    "nav.skills": "Skills",
    "nav.character": "Character",
    "nav.settings": "Settings",
    "nav.memory.subtitle": "Your past chats",
    "nav.skills.subtitle": "Abilities & Tools",
    "nav.character.subtitle": "Personality & Style",
    "nav.settings.subtitle": "Customize Eman",
    "nav.coming_title": "{name}",
    "nav.coming_body": "Coming soon",
    "nav.close": "Close",

    # Info card ("My World")
    "world.title": "My World",
    "world.name.label": "Name:",
    "world.name.value": "Eman",
    "world.mode.label": "Mode:",
    "world.status.label": "Status:",
    "world.language.label": "Language:",
    "world.quote": "Always here to help...",
    "world.mode.auto": "Auto",
    "world.language.bft": "بلتی",
    "world.language.scl": "شینا",
    "world.language.bsk": "بروشسکی",
    "world.language.ur": "اردو",
    "world.language.en": "English",
    "world.language.ur-Latn": "Roman Urdu",
    "world.language.hi": "हिन्दी",
    "world.cpu": "CPU: {value}%",
    "world.ram": "RAM: {value}%",

    # Chat & Notes panel
    "tab.chat": "VOICE",
    "tab.notes": "NOTES",
    "chat.input.placeholder": "Type to Eman...",
    "chat.v3.empty_title": "SYSTEM READY",
    "chat.v3.empty_subtitle": "Your personal AI assistant. How can I help you today?",
    "chat.v3.new_chat": "New chat (Ctrl+N)",
    "chat.v3.history": "Chat history (Ctrl+H)",
    "chat.v3.console": "Eman Console (Ctrl+`)",
    "chat.v3.expand": "Expand chat (Ctrl+E)",
    "chat.v3.collapse_rail": "Collapse chat panel",
    "chat.v3.expand_rail": "Expand chat panel",
    "chat.v3.attach_soon": "Coming soon",
    "chat.v3.stop_tooltip": "Stop generation",
    "chat.v3.previous_session": "Previous conversation",
    "chat.v3.history_search": "Search chats...",
    "chat.v3.group_today": "Today",
    "chat.v3.group_yesterday": "Yesterday",
    "chat.v3.group_earlier": "Earlier",
    "chat.v3.delete_confirm": "Delete this chat?",
    "chat.v3.yes": "Yes",
    "chat.v3.no": "No",
    "chat.v3.console_prompt": "eman:~$ ",
    "chat.v3.console_placeholder": "Type /help for console commands...",
    "chat.v3.filter_all": "All",
    "chat.v3.filter_actions": "Actions",
    "chat.v3.filter_errors": "Errors",
    "chat.v3.copy_log": "Copy",
    "chat.v3.clear_log": "Clear view",
    "chat.input.prompt": ">",
    "chat.tag.online": "Online",
    "chat.tag.offline": "Offline",
    "chat.sender.eman": "Eman",
    "chat.replay.tooltip": "Replay reply",
    "chat.copy.tooltip": "Copy message",
    "chat.copied": "Copied",
    "chat.jump_latest": "Jump to latest",
    "chat.thinking_dots": "Eman is thinking",
    "chat.thinking_line": "eman is thinking {spinner}",
    "chat.thinking_elapsed": "still working {seconds}s",
    "chat.new_output": "new output ↓ (End)",
    "chat.context.copy": "Copy",
    "chat.context.select_all": "Select all",
    "chat.context.copy_last": "Copy last reply",
    "chat.meta.typed": "typed",
    "chat.meta.voice": "voice",
    "chat.meta.prefix": "└ ",
    "chat.source.gemini": "gemini",
    "chat.source.ollama": "ollama",
    "chat.clear": "Clear Chat",
    "chat.clear.tooltip": "Clear current chat conversation",
    "chat.clear.confirm": "Clear the current chat conversation? Saved memories and notes will be kept.",
    "chat.cleared": "Chat cleared. Ready for a new conversation.",
    "chat.empty": "No messages yet. Type a message or tap the mic to start.",
    "chat.stop": "Stop",
    "chat.source.local_command": "local command",
    "chat.source.notes": "notes",
    "chat.source.local_brain": "local brain",
    "chat.source.mock": "mock",
    "chat.meta.branch": "{source} · {seconds}s · {language} · {time}",
    "chat.meta.user": "{source} · {language} · {time}",
    "chat.user_prefix": "you$",
    "chat.eman_prefix": "eman>",
    "chat.system_prefix": "# ",
    "chat.error_prefix": "! ",
    "chat.send.tooltip": "Send message",
    "chat.sender.you": "You",
    "notes.placeholder": "Write your notes here...",

    # Suggestions bar
    "suggestions.title": "Suggestions",
    "suggestions.1": "Play a song",
    "suggestions.2": "Check project progress",
    "suggestions.3": "Lower the volume",
    "suggestions.4": "Show today's tasks",
    "suggestions.more": "More...",
    "suggestions.more_title": "More suggestions",
    "suggestions.divider": "Quick Suggestions:",

    # Confirm overlay
    "confirm.title": "Are you sure you want to do this?",
    "confirm.default_action": "Delete folder 'Project'",
    "confirm.yes": "Yes, do it",
    "confirm.no": "No, cancel",

    # Settings panel
    "settings.title": "Settings",
    "settings.center_display": "Center display",
    "settings.center_portrait": "Portrait",
    "settings.center_particles": "Particle figure",
    "settings.view_mode": "Display detail",
    "settings.reset_assistant": "Reset assistant",
    "settings.open_floating": "Open floating assistant",
    "settings.voice.hands_free_mute": "Mute wake listening",
    "settings.language": "Language",
    "settings.auto_detect": "Auto-detect language",
    "settings.mode": "Mode",
    "settings.permissions": "Permissions",
    "perm.mic.title": "Microphone",
    "perm.mic.subtitle": "To hear your voice",
    "perm.files.title": "Files",
    "perm.files.subtitle": "To open and manage files",
    "perm.system.title": "System control",
    "perm.system.subtitle": "To control your computer",
    "perm.apps.title": "Apps access",
    "perm.apps.subtitle": "To open apps",

    # Settings > Voice section
    "settings.voice": "Voice",
    "settings.voice.mic": "Microphone",
    "settings.voice.mic.default": "System default",
    "settings.voice.speech_lang": "Speech language",
    "settings.voice.speech_lang.auto": "Auto",
    "settings.voice.test_mic": "Test microphone",
    "settings.voice.stop_test": "Stop test",
    "settings.voice.level": "Input level",
    "settings.voice.replies": "Voice replies",
    "settings.voice.test_voice": "Test voice",
    "settings.voice.volume": "Volume",
    "settings.voice.voice_en": "English voice",
    "settings.voice.voice_ur": "Urdu voice",
    "settings.voice.usage": "Voice used this month: {used:,} / {limit:,} characters",
    "settings.voice.attribution": "Voice by ElevenLabs",
    "settings.voice.ur_unavailable": "Urdu voice unavailable on this plan",
    "settings.voice.hands_free": "Hands-free (say Eman)",
    "settings.voice.sensitivity": "Wake sensitivity",
    "settings.voice.consent": "Eman listens to your microphone continuously on this computer to hear its name. Audio used for this is processed locally, is not saved, and is not sent anywhere until Eman hears its name.",
    "handsfree.say_eman": "Say 'Eman'",
    "handsfree.badge": "Hands-free ON",
    "handsfree.muted": "Hands-free Muted",
    "handsfree.mute_tooltip": "Mute / unmute hands-free",

    # Floating mini widget
    "mini.open_full": "Open full window",
    "mini.close": "Close",
    "mini.default_transcript": "Play a song",

    # Debug HUD
    "debug.hud": "FPS: {fps:.1f}  |  Particles: {count}  |  State: {state}  |  Wake: {wake_score:.2f} (#{wake_count})  |  {route}",

    # Brain & connectivity
    "brain.no_key": "Gemini key not found. Add it to the .env file.",
    "brain.offline_reply": "Offline mode has no local brain yet. Switch to Online or Auto.",
    "brain.offline_local_reply": "Offline mode: I can run computer commands and answer from your notes. Try: lower the volume, open Notepad, or ask about your notes.",
    "brain.err.rate_limit_minute": "Too many requests this minute. Please wait a moment.",
    "brain.err.rate_limit_daily": "Daily free limit reached for this model. Try again after the reset, or switch model in .env.",
    "brain.err.free_tier_unavailable": "This model is not available on the free tier.",
    "brain.err.bad_key": "The API key is invalid or not allowed.",
    "brain.err.model": "Model not found. Check GEMINI_MODEL in .env.",
    "brain.err.network_or_timeout": "No internet connection or the request timed out.",
    "brain.err.empty_or_blocked": "Gemini returned no answer. Try rephrasing.",
    "brain.err.unknown": "Something went wrong. See the log file.",
    "brain.err.retry_hint": " Try again in about {seconds} seconds.",
    "brain.still_thinking": "Still thinking...",
    "brain.thinking_elapsed": "Thinking · {seconds}s",
    "brain.still_working": "Still working... {seconds}s",
    "brain.cancel": "Cancel",
    "brain.retry": "Try again",
    "brain.cancelled": "Request cancelled.",
    "brain.mock_notice": "Mock brain active (EMAN_USE_MOCK_BRAIN=1).",
    "chat.you_said": "You said: {text}",
    "chat.tap_to_edit": "Click to edit & resend",
    "lang.name.urdu": "Urdu",
    "lang.name.roman_urdu": "Roman Urdu",
    "lang.name.hindi": "Hindi",
    "lang.name.english": "English",

    # Voice STT / TTS
    "voice.mic_denied": "Microphone permission is turned off in Settings.",
    "voice.no_speech": "I didn't hear anything. Please try speaking again.",
    "voice.stt_missing": "Voice recognition is not ready (install faster-whisper and sounddevice).",
    "voice.mic_error": "Could not access the microphone.",
    "voice.tts_error": "Voice playback is unavailable.",
    "tts.offline_note": "Voice replies need internet for now.",
    "tts.sample_text": "Hello! I am Eman, your voice assistant.",
    "tts.err.invalid_key": "ElevenLabs API key is invalid.",
    "tts.err.quota_exceeded": "Monthly voice credit limit reached. Text replies will continue.",
    "tts.err.rate_limit": "Voice rate limit reached. Try again in a moment.",
    "tts.err.not_found": "ElevenLabs voice or model not found.",
    "tts.err.plan_permission": "This voice needs a paid ElevenLabs plan. Using the default voice.",
    "tts.err.network_timeout": "No internet connection or voice request timed out.",
    "tts.err.other": "Voice playback failed. See the log file.",

    # System actions
    "action.perm.files": "Files permission is turned off in Settings.",
    "action.perm.system": "System control permission is turned off in Settings.",
    "action.perm.apps": "Apps access permission is turned off in Settings.",
    "action.song.playing": "Playing {name}.",
    "action.song.not_found": "I couldn't find any audio files in Music, Downloads, or Desktop.",
    "action.volume.down": "Lowered the system volume.",
    "action.volume.up": "Increased the system volume.",
    "action.volume.mute": "Toggled system mute.",
    "action.app.opened": "Opened {name}.",
    "action.app.failed": "Could not open {name}.",
    "action.folder.opened": "Opened your {name} folder.",
    "action.cancelled": "Action cancelled.",
    "action.deleted": "Deleted {target}.",
    "action.delete.not_found": "Could not find {target} to delete.",
    "action.power.scheduled": "{action} scheduled in 5 seconds.",
}


_ACTIVE_STRINGS: dict[str, str] = STRINGS_EN


def set_active_strings(strings: dict[str, str]) -> None:
    """Replace the active string table (used when adding new locales)."""
    global _ACTIVE_STRINGS
    _ACTIVE_STRINGS = strings


def tr_key(key: str, **kwargs: object) -> str:
    """Look up a localized UI string by key and optionally format placeholders."""
    template = _ACTIVE_STRINGS.get(key) or STRINGS_EN.get(key) or key
    if kwargs:
        try:
            return template.format(**kwargs)
        except (KeyError, ValueError):
            return template
    return template
