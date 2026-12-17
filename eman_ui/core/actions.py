"""Windows system actions router with permission checks and ConfirmOverlay support."""

from __future__ import annotations

import ctypes
import os
import random
import re
import shutil
import subprocess
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from PySide6.QtWidgets import QApplication

from core.settings_store import SettingsStore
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

    def __init__(self, store: SettingsStore) -> None:
        self._store = store

    def handle(self, text: str) -> ActionOutcome:
        """Evaluate user text locally; return ActionOutcome(handled=True) if matched."""
        clean = text.strip()
        lower = clean.lower()

        # 1. Sensitive / destructive actions -> require ConfirmOverlay
        if any(tok in lower for tok in ("shutdown", "shut down", "restart pc", "reboot")):
            return self._confirm_power("restart" in lower or "reboot" in lower)

        del_match = re.search(r"delete\s+(?:folder|file)?\s*['\"]?([^'\"]+)['\"]?", lower)
        if del_match:
            return self._confirm_delete(del_match.group(1).strip())

        # 2. Play song / music from local system
        if any(
            kw in lower
            for kw in ("play a song", "play song", "play music", "gaana", "song play")
        ) or lower.startswith("play "):
            query = ""
            m = re.match(r"play\s+(?:the\s+song\s+|song\s+|music\s+)?(.+)", lower)
            if m:
                candidate = m.group(1).strip()
                if candidate not in ("a song", "song", "music", "something", "koi song", "mere system se"):
                    query = candidate
            return self._play_local_song(query)

        # 3. Volume controls
        if any(kw in lower for kw in ("lower the volume", "volume down", "decrease volume", "awaz kam")):
            return self._adjust_volume(0xAE, 5, "action.volume.down")
        if any(kw in lower for kw in ("raise the volume", "volume up", "increase volume", "awaz barha", "awaz tez")):
            return self._adjust_volume(0xAF, 5, "action.volume.up")
        if "mute" in lower:
            return self._adjust_volume(0xAD, 1, "action.volume.mute")

        # 4. Open folders or apps
        if lower.startswith("open "):
            target = lower[5:].strip()
            for key, (label, folder_path) in _FOLDER_MAP.items():
                if key in target:
                    return self._open_folder(label, folder_path)
            for key, (label, cmd) in _APP_MAP.items():
                if key in target:
                    return self._open_app(label, cmd)

        # 5. Show today's tasks from local Notes if present
        if "today's tasks" in lower or "todays tasks" in lower:
            notes = self._store.notes.strip()
            if notes:
                lines = [ln.strip(" -•") for ln in notes.splitlines() if ln.strip()]
                preview = "; ".join(lines[:4])
                return ActionOutcome(True, f"Your saved tasks: {preview}.")

        return ActionOutcome(handled=False)

    def execute_tag(self, name: str, params: dict[str, str]) -> ActionOutcome:
        """Execute an [[ACTION:...]] emitted by Gemini."""
        if name == "PLAY_SONG":
            return self._play_local_song(params.get("query", ""))
        if name == "OPEN_APP":
            target = params.get("target", "").lower()
            for key, (label, cmd) in _APP_MAP.items():
                if key in target:
                    return self._open_app(label, cmd)
            return self._open_app(target or "App", target)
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
        return ActionOutcome(handled=False)

    # ------------------------------------------------------------------
    # Action implementations
    # ------------------------------------------------------------------

    def _play_local_song(self, query: str = "") -> ActionOutcome:
        if not self._store.get_permission("files"):
            return ActionOutcome(True, tr_key("action.perm.files"), is_error=True)

        search_dirs = [
            Path.home() / "Music",
            Path.home() / "Downloads",
            Path.home() / "Desktop",
        ]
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
            chosen = random.choice(tracks)

        try:
            os.startfile(str(chosen))  # type: ignore[attr-defined]
            return ActionOutcome(True, tr_key("action.song.playing", name=chosen.stem))
        except OSError:
            return ActionOutcome(True, tr_key("action.app.failed", name=chosen.name), is_error=True)

    def _adjust_volume(self, vk_code: int, steps: int, msg_key: str) -> ActionOutcome:
        if not self._store.get_permission("system_control"):
            return ActionOutcome(True, tr_key("action.perm.system"), is_error=True)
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

    def _create_file(self, filename: str, content: str) -> ActionOutcome:
        if not self._store.get_permission("files"):
            return ActionOutcome(True, tr_key("action.perm.files"), is_error=True)
        safe_name = Path(filename).name or "eman_note.txt"
        dest = Path.home() / "Desktop" / safe_name
        try:
            dest.write_text(content, encoding="utf-8")
            return ActionOutcome(True, f"Saved {safe_name} on your Desktop.")
        except OSError:
            return ActionOutcome(True, tr_key("action.app.failed", name=safe_name), is_error=True)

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
        return ActionOutcome(
            handled=True,
            confirm_label=label,
            confirm_callback=lambda f=flag, l=label: self._run_power(f, l),
        )

    def _confirm_delete(self, raw_target: str) -> ActionOutcome:
        if not self._store.get_permission("files"):
            return ActionOutcome(True, tr_key("action.perm.files"), is_error=True)
        label = f"Delete '{raw_target}'"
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
