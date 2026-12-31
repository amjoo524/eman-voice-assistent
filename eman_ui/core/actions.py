"""Windows system actions router with permission checks and ConfirmOverlay support."""

from __future__ import annotations

import ctypes
import datetime as dt
import difflib
import json
import logging
import os
import random
import re
import shutil
import subprocess
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

try:
    import psutil
except ImportError:  # pragma: no cover - psutil is an existing dependency
    psutil = None

from PySide6.QtWidgets import QApplication

from core.settings_store import SettingsStore
from core.intents import IntentMatch, detect_script_language, match_intent, normalize_text
from core.memory_store import MemoryStore
from core.reply_templates import reply as command_reply
from core.strings_en import tr_key

_AUDIO_EXTS = frozenset({".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".wma"})

_APP_MAP: dict[str, tuple[str, str]] = {
    "notepad": ("Notepad", "notepad.exe"),
    "calculator": ("Calculator", "calc.exe"),
    "calc": ("Calculator", "calc.exe"),
    "chrome": ("Google Chrome", "chrome.exe"),
    "edge": ("Microsoft Edge", "msedge.exe"),
    "explorer": ("File Explorer", "explorer.exe"),
    "paint": ("Paint", "mspaint.exe"),
    "cmd": ("Command Prompt", "cmd.exe"),
    "terminal": ("Terminal", "wt.exe"),
    "vscode": ("VS Code", "code"),
    "vs code": ("VS Code", "code"),
    "settings": ("Windows Settings", "ms-settings:"),
    "taskmgr": ("Task Manager", "taskmgr.exe"),
    "task manager": ("Task Manager", "taskmgr.exe"),
    "spotify": ("Spotify", "spotify:"),
    "whatsapp": ("WhatsApp", "whatsapp:"),
}

_FOLDER_MAP: dict[str, tuple[str, Path]] = {
    "music": ("Music", Path.home() / "Music"),
    "downloads": ("Downloads", Path.home() / "Downloads"),
    "documents": ("Documents", Path.home() / "Documents"),
    "desktop": ("Desktop", Path.home() / "Desktop"),
    "pictures": ("Pictures", Path.home() / "Pictures"),
}

_TAG_RE = re.compile(r"\[\[ACTION:([A-Z_]+)(?:\|([^\]]*))?\]\]")


@dataclass
class ActionOutcome:
    """Result of evaluating or executing a user command."""

    handled: bool
    reply: str = ""
    is_error: bool = False
    confirm_label: str = ""
    confirm_callback: Callable[[], str] | None = None
    payload: dict[str, str] | None = None


def extract_action_tag(text: str) -> tuple[str, str | None, dict[str, str]]:
    """Strip [[ACTION:NAME|k=v|...]] from text and return (clean_text, name, params)."""
    match = _TAG_RE.search(text)
    if not match:
        return text.strip(), None, {}

    name = match.group(1).strip()
    raw_params = match.group(2) or ""
    params: dict[str, str] = {}
    for part in raw_params.split("|"):
        if "=" in part:
            k, v = part.split("=", 1)
            params[k.strip().lower()] = v.strip()

    clean = _TAG_RE.sub("", text).strip()
    return clean, name, params


class ActionRouter:
    """Matches natural-language system commands and executes them safely on Windows."""

    def __init__(
        self,
        store: SettingsStore,
        project_root: Path | None = None,
        memory_store: MemoryStore | None = None,
    ) -> None:
        super().__init__() if False else None
        self._store = store
        self._memory_store = memory_store
        self._project_root = project_root or Path(__file__).resolve().parent.parent
        self._config_path = self._project_root / "config" / "local_commands.json"
        self._log_path = self._project_root / "logs" / "actions.log"
        self.config = self._load_config()
        self.last_route = "route: brain"
        self._last_message = ""
        self.last_created_files: list[Path] = []
        self._file_base_dir: Path | None = None

    def _load_config(self) -> dict[str, object]:
        values: dict[str, object] = {
            "enabled": True, "confidence_threshold": 0.75,
            "legacy_substring_fallback": False, "allow_real_delete": False,
            "allow_power_commands": False, "music_dir": "~/Music", "apps": {}, "folders": {},
        }
        try:
            raw = json.loads(self._config_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                values.update(raw)
        except (OSError, ValueError, TypeError):
            pass
        return values

    def _log_action(self, intent: str, slots: dict[str, str], result: str) -> None:
        try:
            self._log_path.parent.mkdir(parents=True, exist_ok=True)
            record = {"time": dt.datetime.now().astimezone().isoformat(timespec="milliseconds"),
                      "intent": intent, "slots": slots, "result": result}
            with self._log_path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError:
            logging.getLogger("eman.actions").exception("Could not append action log")

    def _route_intent(self, match: IntentMatch) -> ActionOutcome:
        name, slots = match.intent, match.slots
        language = detect_script_language(self._last_message)
        if name == "volume_down":
            outcome = self._adjust_volume(0xAE, int(slots.get("steps", "5")), "action.volume.down")
            outcome = self._localize_volume(outcome, language, "volume_down")
        elif name == "volume_up":
            outcome = self._adjust_volume(0xAF, int(slots.get("steps", "5")), "action.volume.up")
            outcome = self._localize_volume(outcome, language, "volume_up")
        elif name == "mute_toggle":
            outcome = self._adjust_volume(0xAD, 1, "action.volume.mute")
            outcome = self._localize_volume(outcome, language, "mute_toggle")
        elif name == "play_music":
            music_dir = str(self.config.get("music_dir", "")).strip()
            outcome = (ActionOutcome(True, command_reply(language, "music_unset"), is_error=True)
                       if not music_dir else self._play_local_song(slots.get("query", ""), music_dir=music_dir))
            if outcome.is_error:
                if not self._store.get_permission("files"):
                    key = "permission_files"
                elif "couldn't find" in outcome.reply.lower():
                    key = "music_not_found"
                else:
                    key = "action_failed"
                outcome = ActionOutcome(True, command_reply(language, key), is_error=True)
            elif outcome.reply.startswith("Playing "):
                outcome = ActionOutcome(True, command_reply(language, "music_playing", name=outcome.reply[8:].rstrip(".")))
        elif name == "open_app":
            outcome = self._open_configured_target(self._last_message, language)
        elif name == "time_now":
            outcome = ActionOutcome(True, command_reply(language, "time_now", value=dt.datetime.now().strftime("%H:%M")))
        elif name == "date_today":
            outcome = ActionOutcome(True, command_reply(language, "date_today", value=dt.date.today().isoformat()))
        elif name == "system_status":
            cpu = f"{psutil.cpu_percent(interval=None):.0f}" if psutil is not None else "not measured"
            memory = f"{psutil.virtual_memory().percent:.0f}" if psutil is not None else "not measured"
            outcome = ActionOutcome(True, command_reply(language, "system_status", cpu=cpu, memory=memory))
        elif name == "show_tasks":
            items: list[str] = []
            if self._memory_store is not None:
                for mem in self._memory_store.list_memories(limit=10):
                    if mem.content not in items:
                        items.append(mem.content)
            notes = self._store.notes.strip()
            if notes:
                for line in notes.splitlines():
                    clean_line = line.strip(" -•")
                    if clean_line and clean_line not in items:
                        items.append(clean_line)
            if items:
                outcome = ActionOutcome(True, command_reply(language, "show_tasks", value="; ".join(items[:6])))
            else:
                outcome = ActionOutcome(True, command_reply(language, "not_found"))
        elif name == "remember_note":
            if not getattr(self._store, "memory_enabled", True):
                outcome = ActionOutcome(True, command_reply(language, "remember_disabled"))
            else:
                note_text = self._extract_remember_text(self._last_message)
                if not note_text:
                    outcome = ActionOutcome(True, command_reply(language, "remember_empty"))
                else:
                    if self._memory_store is not None:
                        self._memory_store.add_memory(note_text, kind="note")
                    if hasattr(self._store, "set_notes"):
                        existing = self._store.notes.strip()
                        updated = f"{existing}\n- {note_text}".strip() if existing else f"- {note_text}"
                        self._store.set_notes(updated)
                    outcome = ActionOutcome(True, command_reply(language, "remember_saved", value=note_text))
        elif name == "delete_folder_demo":
            outcome = self._confirm_delete(self._delete_target(self._last_message))
            if outcome.is_error and not self._store.get_permission("files"):
                outcome = ActionOutcome(True, command_reply(language, "permission_files"), is_error=True)
        elif name == "power_command":
            outcome = self._confirm_power(slots.get("action") == "restart")
            if outcome.is_error and not self._store.get_permission("system_control"):
                outcome = ActionOutcome(True, command_reply(language, "permission_system"), is_error=True)
        elif name == "whatsapp_send":
            outcome = self._prepare_whatsapp(slots.get("to", ""), slots.get("message", ""), language)
        elif name == "whatsapp_cancel":
            outcome = ActionOutcome(True, "WhatsApp message cancel kar diya.", payload={"kind": "whatsapp_cancel"})
        elif name == "abandon_topic":
            outcome = ActionOutcome(
                True,
                "Okay, I've dropped that. What would you like to do next?",
                payload={"kind": "abandon_topic"},
            )
        elif name == "where_last_file":
            outcome = self._describe_last_created_files()
        elif name == "open_last_file":
            outcome = self._open_last_created_file()
        elif name == "retry_last":
            outcome = ActionOutcome(True, "", payload={"kind": "retry_last"})
        elif name == "create_text_file":
            outcome = self._create_file(
                slots.get("filename", "eman_note.txt"),
                slots.get("content", "Created by Eman AI Assistant.\n"),
                location=slots.get("location", "desktop"),
            )
        elif name == "create_calculator_project":
            outcome = self._create_calculator_project(location=slots.get("location", "desktop"))
        elif name == "write_file_content":
            if not self._store.get_permission("files"):
                outcome = ActionOutcome(True, tr_key("action.perm.files"), is_error=True)
            else:
                outcome = ActionOutcome(
                    True,
                    f"{slots.get('filename', 'test.txt')} ke liye content tayyar kar raha hoon...",
                    payload={
                        "kind": "llm_write_file",
                        "filename": slots.get("filename", "test.txt"),
                        "topic": slots.get("topic", ""),
                        "location": slots.get("location", "desktop"),
                    },
                )
        elif name in {
            "whatsapp_open_chat",
            "whatsapp_unread",
            "whatsapp_read",
            "whatsapp_stop_reading",
            "whatsapp_file",
            "whatsapp_reminder_add",
            "whatsapp_reminder_list",
            "whatsapp_reminder_cancel",
            "whatsapp_schedule_add",
        }:
            if name != "whatsapp_stop_reading" and not self._store.get_permission("apps_access"):
                outcome = ActionOutcome(True, command_reply(language, "permission_apps"), is_error=True)
            else:
                outcome = ActionOutcome(
                    True,
                    "",
                    payload={"kind": name, **slots},
                )
        else:
            outcome = ActionOutcome(False)
        self._log_action(name, slots, outcome.reply or ("confirmation requested" if outcome.confirm_callback else "handled"))
        return outcome

    @staticmethod
    def _extract_remember_text(raw: str) -> str:
        text = raw.strip()
        pattern = re.compile(
            r"^(?:hey\s+eman|eman|ایمان|ईमान)?[\s,،:]*?(?:please\s+)?(?:remember\s+that|remember|yaad\s+rakho\s+ke|yaad\s+rakho\s+k|yaad\s+rakho|یاد\s+رکھو\s+کہ|یاد\s+رکھو|याद\s+रखो\s+कि|याद\s+रखो)\b[\s,،:]*",
            re.IGNORECASE,
        )
        cleaned = pattern.sub("", text).strip(" .۔")
        return cleaned

    @staticmethod
    def _localize_volume(outcome: ActionOutcome, language: str, key: str) -> ActionOutcome:
        if outcome.is_error:
            return ActionOutcome(True, command_reply(language, "permission_system"), is_error=True)
        if not outcome.reply.startswith("Dry-run:"):
            return ActionOutcome(True, command_reply(language, key))
        return outcome

    def _open_configured_target(self, text: str, language: str) -> ActionOutcome:
        normalized = normalize_text(text)
        for config_key, map_table, method in (
            ("apps", _APP_MAP, self._open_app), ("folders", _FOLDER_MAP, self._open_folder),
        ):
            aliases = self.config.get(config_key, {})
            if not isinstance(aliases, dict):
                continue
            for key, values in aliases.items():
                if not isinstance(values, list) or not any(normalize_text(str(alias)) in normalized for alias in values):
                    continue
                mapped = map_table.get(str(key).lower())
                if mapped:
                    outcome = method(*mapped)
                    if outcome.is_error:
                        permission = "permission_apps" if config_key == "apps" else "permission_files"
                        permission_key = "apps_access" if config_key == "apps" else "files"
                        if not self._store.get_permission(permission_key):
                            return ActionOutcome(True, command_reply(language, permission), is_error=True)
                        return outcome
                    if outcome.reply.startswith("Dry-run:"):
                        return outcome
                    template_key = "app_opened" if config_key == "apps" else "folder_opened"
                    return ActionOutcome(True, command_reply(language, template_key, name=mapped[0]))
        return ActionOutcome(True, command_reply(language, "app_unavailable"), is_error=True)

    @staticmethod
    def _delete_target(text: str) -> str:
        existing_phrase = re.search(r"delete\s+(?:(?:file|folder)\s+)?[\"']?(.+?)[\"']?$", text.strip().lower())
        if existing_phrase:
            return existing_phrase.group(1).strip()
        parts = normalize_text(text).split()
        if parts and parts[0] in {"delete", "remove", "erase", "hatao", "mitao", "حذف", "مٹاؤ", "हटाओ", "मिटाओ"}:
            parts = parts[1:]
        if parts and parts[0] in {"file", "folder", "فائل", "فولڈر", "फ़ाइल", "फ़ोल्डर"}:
            parts = parts[1:]
        return " ".join(parts)

    def handle(self, text: str) -> ActionOutcome:
        """Route local commands first; unmatched text continues to the selected brain."""
        self._last_message = text.strip()
        match = match_intent(self._last_message, self.config)
        if match is None:
            self.last_route = "route: brain"
            return ActionOutcome(handled=False)
        self.last_route = f"route: intent {match.intent} {match.confidence:.2f}"
        outcome = self._route_intent(match)
        if outcome.confirm_callback is not None:
            callback = outcome.confirm_callback
            outcome.confirm_callback = lambda cb=callback, matched=match: self._confirmed_action(matched, cb)
        return outcome

    def _confirmed_action(self, match: IntentMatch, callback: Callable[[], str]) -> str:
        result = callback()
        self._log_action(match.intent, match.slots, result)
        return result

    def execute_tag(self, name: str, params: dict[str, str]) -> ActionOutcome:
        """Execute an [[ACTION:...]] emitted by Gemini."""
        if name == "PLAY_SONG":
            return self._play_local_song(params.get("query", ""))
        if name == "OPEN_APP":
            target = params.get("target", "").lower()
            return self._open_configured_target(target, detect_script_language(target))
        if name == "OPEN_FOLDER":
            target = params.get("target", "").lower()
            for key, (label, folder_path) in _FOLDER_MAP.items():
                if key in target:
                    return self._open_folder(label, folder_path)
            return ActionOutcome(True, tr_key("action.app.failed", name=target), is_error=True)
        if name == "OPEN_URL":
            return self._open_url(params.get("url", ""))
        if name == "VOLUME":
            direction = params.get("dir", "down").lower()
            if direction == "up":
                return self._adjust_volume(0xAF, 5, "action.volume.up")
            if direction == "mute":
                return self._adjust_volume(0xAD, 1, "action.volume.mute")
            return self._adjust_volume(0xAE, 5, "action.volume.down")
        if name == "CREATE_FILE":
            return self._create_file(params.get("name", "note.txt"), params.get("content", ""))
        if name == "SCREENSHOT":
            return self._take_screenshot()
        if name == "LOCK_PC":
            return self._lock_pc()
        if name == "POWER":
            return self._confirm_power(params.get("mode", "shutdown").lower() == "restart")
        if name == "DELETE":
            return self._confirm_delete(params.get("target", ""))
        if name == "WHATSAPP_SEND":
            return self._prepare_whatsapp(params.get("to", ""), params.get("message", ""), "english")
        return ActionOutcome(handled=False)

    # ------------------------------------------------------------------
    # Action implementations
    # ------------------------------------------------------------------

    def _prepare_whatsapp(self, recipient: str, message: str, language: str) -> ActionOutcome:
        if not self._store.get_permission("apps_access"):
            return ActionOutcome(True, command_reply(language, "permission_apps"), is_error=True)
        clean_to = recipient.strip()
        clean_msg = message.strip()
        if not clean_to:
            return ActionOutcome(
                True,
                "Kis contact ko WhatsApp message bhejna hai?",
                payload={"kind": "whatsapp_need_recipient", "message": clean_msg},
            )
        if not clean_msg:
            return ActionOutcome(
                True,
                f"{clean_to} ko kya message bhejna hai?",
                payload={"kind": "whatsapp_need_message", "to": clean_to},
            )
        return ActionOutcome(
            True,
            f"{clean_to} ke liye WhatsApp chat aur message tayyar kar raha hoon...",
            payload={"kind": "whatsapp_send", "to": clean_to, "message": clean_msg},
        )

    def _play_local_song(self, query: str = "", music_dir: str | None = None) -> ActionOutcome:
        if not self._store.get_permission("files"):
            return ActionOutcome(True, tr_key("action.perm.files"), is_error=True)
        if os.environ.get("EMAN_ACTIONS_DRY_RUN") == "1":
            return ActionOutcome(True, "Dry-run: play local music.")

        search_dirs = [Path(music_dir).expanduser()] if music_dir else []
        for folder in (Path.home() / "Music", Path.home() / "Downloads", Path.home() / "Desktop"):
            if folder not in search_dirs:
                search_dirs.append(folder)
        tracks: list[Path] = []
        for folder in search_dirs:
            if folder.exists():
                for item in folder.rglob("*"):
                    if item.is_file() and item.suffix.lower() in _AUDIO_EXTS:
                        tracks.append(item)
                        if len(tracks) >= 200:
                            break

        if not tracks:
            return ActionOutcome(True, tr_key("action.song.not_found"), is_error=True)

        chosen: Path | None = None
        clean_q = query.strip().lower()
        if clean_q:
            for track in tracks:
                if clean_q in track.stem.lower():
                    chosen = track
                    break
            if chosen is None:
                fuzzy_names = {normalize_text(track.stem): track for track in tracks}
                try:
                    fuzzy_cutoff = max(0.0, min(1.0, float(self.config.get("confidence_threshold", 0.75))))
                except (TypeError, ValueError):
                    fuzzy_cutoff = 0.75
                close = difflib.get_close_matches(
                    normalize_text(clean_q),
                    list(fuzzy_names),
                    n=1,
                    cutoff=fuzzy_cutoff,
                )
                if close:
                    chosen = fuzzy_names[close[0]]
        if chosen is None:
            chosen = random.choice(tracks)

        try:
            os.startfile(str(chosen))  # type: ignore[attr-defined]
            return ActionOutcome(True, tr_key("action.song.playing", name=chosen.stem))
        except OSError:
            return ActionOutcome(True, tr_key("action.app.failed", name=chosen.name), is_error=True)

    def _adjust_volume(self, vk_code: int, steps: int, msg_key: str) -> ActionOutcome:
        if not self._store.get_permission("system_control"):
            return ActionOutcome(True, tr_key("action.perm.system"), is_error=True)
        if os.environ.get("EMAN_ACTIONS_DRY_RUN") == "1":
            return ActionOutcome(True, "Dry-run: volume command.")
        try:
            user32 = ctypes.windll.user32
            for _ in range(steps):
                user32.keybd_event(vk_code, 0, 0, 0)
                user32.keybd_event(vk_code, 0, 2, 0)
            return ActionOutcome(True, tr_key(msg_key))
        except Exception:  # noqa: BLE001
            return ActionOutcome(True, tr_key("action.perm.system"), is_error=True)

    def _open_folder(self, label: str, folder_path: Path) -> ActionOutcome:
        if not self._store.get_permission("files"):
            return ActionOutcome(True, tr_key("action.perm.files"), is_error=True)
        if os.environ.get("EMAN_ACTIONS_DRY_RUN") == "1":
            return ActionOutcome(True, f"Dry-run: open folder {label}.")
        if not folder_path.exists():
            return ActionOutcome(True, tr_key("action.app.failed", name=label), is_error=True)
        try:
            os.startfile(str(folder_path))  # type: ignore[attr-defined]
            return ActionOutcome(True, tr_key("action.folder.opened", name=label))
        except OSError:
            return ActionOutcome(True, tr_key("action.app.failed", name=label), is_error=True)

    def _open_app(self, label: str, cmd: str) -> ActionOutcome:
        if not self._store.get_permission("apps_access"):
            return ActionOutcome(True, tr_key("action.perm.apps"), is_error=True)
        if os.environ.get("EMAN_ACTIONS_DRY_RUN") == "1":
            return ActionOutcome(True, f"Dry-run: open app {label}.")
        if not cmd:
            return ActionOutcome(True, tr_key("action.app.failed", name=label), is_error=True)
        try:
            if cmd.endswith(":"):
                os.startfile(cmd)  # type: ignore[attr-defined]
            else:
                subprocess.Popen([cmd], shell=False)
            return ActionOutcome(True, tr_key("action.app.opened", name=label))
        except OSError:
            return ActionOutcome(True, tr_key("action.app.failed", name=label), is_error=True)

    def _open_url(self, url: str) -> ActionOutcome:
        if not self._store.get_permission("apps_access"):
            return ActionOutcome(True, tr_key("action.perm.apps"), is_error=True)
        if not url.startswith(("http://", "https://")):
            url = f"https://{url}"
        webbrowser.open(url)
        return ActionOutcome(True, f"Opened {url}.")

    def _resolve_safe_dir(self, location: str = "desktop") -> Path:
        base = self._file_base_dir or Path.home()
        folder_map = {
            "desktop": base / "Desktop",
            "documents": base / "Documents",
            "downloads": base / "Downloads",
        }
        return folder_map.get(location.lower().strip(), base / "Desktop")

    def _describe_last_created_files(self) -> ActionOutcome:
        existing = [p for p in self.last_created_files if p.exists()]
        if not existing:
            return ActionOutcome(
                True,
                "No verified file has been created in this session yet.",
            )
        if len(existing) == 1:
            return ActionOutcome(True, f"Your file is saved at: {existing[0]}")
        lines = "\n".join(f"- {p}" for p in existing)
        return ActionOutcome(True, f"Your project files are saved at:\n{lines}")

    def _open_last_created_file(self) -> ActionOutcome:
        if not self._store.get_permission("files"):
            return ActionOutcome(True, tr_key("action.perm.files"), is_error=True)
        existing = [p for p in self.last_created_files if p.exists()]
        if not existing:
            return ActionOutcome(True, "No verified file has been created in this session yet.", is_error=True)
        target = existing[0]
        try:
            os.startfile(str(target))  # type: ignore[attr-defined]
            return ActionOutcome(True, f"Opened {target}.")
        except OSError as exc:
            return ActionOutcome(True, f"Could not open {target}: {exc}", is_error=True)

    def _create_file(
        self, filename: str, content: str, location: str = "desktop", *, allow_overwrite: bool = False
    ) -> ActionOutcome:
        if not self._store.get_permission("files"):
            return ActionOutcome(True, tr_key("action.perm.files"), is_error=True)
        safe_name = Path(filename).name or "eman_note.txt"
        dest_dir = self._resolve_safe_dir(location)
        dest = dest_dir / safe_name

        def _write_and_verify() -> str:
            try:
                dest_dir.mkdir(parents=True, exist_ok=True)
                dest.write_text(content, encoding="utf-8")
                if not dest.is_file() or dest.read_text(encoding="utf-8") != content:
                    return f"File verification failed for {dest}."
                self.last_created_files = [dest]
                return f"Created and verified file at: {dest}"
            except OSError as exc:
                return f"Failed to create {dest}: {exc}"

        if dest.exists() and not allow_overwrite:
            return ActionOutcome(
                handled=True,
                confirm_label=f"Overwrite existing file?\n{dest}",
                confirm_callback=_write_and_verify,
            )
        msg = _write_and_verify()
        return ActionOutcome(True, msg, is_error=not msg.startswith("Created and verified"))

    def _create_calculator_project(self, location: str = "desktop") -> ActionOutcome:
        if not self._store.get_permission("files"):
            return ActionOutcome(True, tr_key("action.perm.files"), is_error=True)
        proj_dir = self._resolve_safe_dir(location) / "calculator"
        files = {
            "index.html": (
                "<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n"
                "  <meta charset=\"UTF-8\">\n  <title>Eman Calculator</title>\n"
                "  <link rel=\"stylesheet\" href=\"style.css\">\n</head>\n<body>\n"
                "  <div class=\"calc\">\n"
                "    <input id=\"display\" type=\"text\" readonly value=\"0\">\n"
                "    <div class=\"keys\">\n"
                "      <button onclick=\"clearDisplay()\">C</button><button onclick=\"press('/')\">/</button>"
                "<button onclick=\"press('*')\">*</button><button onclick=\"press('-')\">-</button>\n"
                "      <button onclick=\"press('7')\">7</button><button onclick=\"press('8')\">8</button>"
                "<button onclick=\"press('9')\">9</button><button onclick=\"press('+')\">+</button>\n"
                "      <button onclick=\"press('4')\">4</button><button onclick=\"press('5')\">5</button>"
                "<button onclick=\"press('6')\">6</button><button onclick=\"calculate()\">=</button>\n"
                "      <button onclick=\"press('1')\">1</button><button onclick=\"press('2')\">2</button>"
                "<button onclick=\"press('3')\">3</button><button onclick=\"press('0')\">0</button>\n"
                "    </div>\n  </div>\n  <script src=\"script.js\"></script>\n</body>\n</html>\n"
            ),
            "style.css": (
                "body { font-family: Arial, sans-serif; background: #0f172a; color: #f8fafc; display: flex; justify-content: center; align-items: center; height: 100vh; margin: 0; }\n"
                ".calc { background: #1e293b; padding: 16px; border-radius: 12px; width: 240px; }\n"
                "#display { width: 100%; font-size: 1.5rem; text-align: right; margin-bottom: 10px; padding: 8px; box-sizing: border-box; }\n"
                ".keys { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; }\n"
                "button { padding: 12px; font-size: 1.1rem; border: none; border-radius: 6px; background: #334155; color: #fff; cursor: pointer; }\n"
                "button:hover { background: #0ea5e9; }\n"
            ),
            "script.js": (
                "let expr = '';\n"
                "const disp = document.getElementById('display');\n"
                "function press(ch) { expr += ch; disp.value = expr; }\n"
                "function clearDisplay() { expr = ''; disp.value = '0'; }\n"
                "function calculate() {\n"
                "  try { expr = String(Function('\"use strict\"; return (' + expr + ')')()); disp.value = expr; }\n"
                "  catch (e) { disp.value = 'Error'; expr = ''; }\n"
                "}\n"
            ),
        }
        created: list[Path] = []
        try:
            proj_dir.mkdir(parents=True, exist_ok=True)
            for fname, body in files.items():
                target = proj_dir / fname
                target.write_text(body, encoding="utf-8")
                if not target.is_file() or target.stat().st_size == 0:
                    return ActionOutcome(True, f"Verification failed for {target}.", is_error=True)
                created.append(target)
            self.last_created_files = created
            paths_str = "\n".join(f"- {p}" for p in created)
            return ActionOutcome(True, f"Created and verified calculator project:\n{paths_str}")
        except OSError as exc:
            return ActionOutcome(True, f"Failed to create calculator project at {proj_dir}: {exc}", is_error=True)

    def _take_screenshot(self) -> ActionOutcome:
        if not self._store.get_permission("system_control"):
            return ActionOutcome(True, tr_key("action.perm.system"), is_error=True)
        screen = QApplication.primaryScreen()
        if screen is None:
            return ActionOutcome(True, tr_key("action.app.failed", name="Screenshot"), is_error=True)
        dest = Path.home() / "Pictures" / "eman_screenshot.png"
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            screen.grabWindow(0).save(str(dest), "PNG")
            return ActionOutcome(True, f"Saved screenshot to {dest.name} in Pictures.")
        except Exception:  # noqa: BLE001
            return ActionOutcome(True, tr_key("action.app.failed", name="Screenshot"), is_error=True)

    def _lock_pc(self) -> ActionOutcome:
        if not self._store.get_permission("system_control"):
            return ActionOutcome(True, tr_key("action.perm.system"), is_error=True)
        try:
            ctypes.windll.user32.LockWorkStation()
            return ActionOutcome(True, "Locked your computer.")
        except Exception:  # noqa: BLE001
            return ActionOutcome(True, tr_key("action.perm.system"), is_error=True)

    def _confirm_power(self, is_restart: bool) -> ActionOutcome:
        if not self._store.get_permission("system_control"):
            return ActionOutcome(True, tr_key("action.perm.system"), is_error=True)
        label = "Restart computer" if is_restart else "Shut down computer"
        flag = "/r" if is_restart else "/s"
        language = detect_script_language(getattr(self, "_last_message", ""))
        if not bool(self.config.get("allow_power_commands", False)):
            return ActionOutcome(
                handled=True, confirm_label=label,
                confirm_callback=lambda: command_reply(language, "demo"),
            )
        if os.environ.get("EMAN_ACTIONS_DRY_RUN") == "1":
            return ActionOutcome(
                handled=True, confirm_label=label,
                confirm_callback=lambda: f"Dry-run: power command {flag}.",
            )
        return ActionOutcome(
            handled=True,
            confirm_label=label,
            confirm_callback=lambda f=flag, l=label: self._run_power(f, l),
        )

    def _confirm_delete(self, raw_target: str) -> ActionOutcome:
        if not self._store.get_permission("files"):
            return ActionOutcome(True, tr_key("action.perm.files"), is_error=True)
        label = f"Delete '{raw_target}'"
        language = detect_script_language(getattr(self, "_last_message", ""))
        if not bool(self.config.get("allow_real_delete", False)):
            return ActionOutcome(
                handled=True, confirm_label=label,
                confirm_callback=lambda: command_reply(language, "demo"),
            )
        if os.environ.get("EMAN_ACTIONS_DRY_RUN") == "1":
            return ActionOutcome(
                handled=True, confirm_label=label,
                confirm_callback=lambda: f"Dry-run: delete {raw_target}.",
            )
        return ActionOutcome(
            handled=True,
            confirm_label=label,
            confirm_callback=lambda t=raw_target: self._delete_user_item(t),
        )

    @staticmethod
    def _run_power(flag: str, label: str) -> str:
        try:
            subprocess.Popen(["shutdown", flag, "/t", "5"], shell=False)
            return tr_key("action.power.scheduled", action=label)
        except OSError:
            return tr_key("action.app.failed", name=label)

    @staticmethod
    def _delete_user_item(name: str) -> str:
        for base in (Path.home() / "Desktop", Path.home() / "Documents", Path.home() / "Downloads"):
            candidate = base / name
            if candidate.exists():
                try:
                    if candidate.is_dir():
                        shutil.rmtree(candidate)
                    else:
                        candidate.unlink()
                    return tr_key("action.deleted", target=name)
                except OSError:
                    return tr_key("action.app.failed", name=name)
        return tr_key("action.delete.not_found", target=name)
