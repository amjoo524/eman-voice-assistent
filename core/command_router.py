"""Modular local PC command router for Eman.

Routes voice/text commands to safe offline handlers. Commands are split
into SAFE (always allowed) and SENSITIVE (require safety confirmation
via SafetyConfirmationDialog).

All handlers run locally and work without internet access.
"""

from __future__ import annotations

import os
import subprocess
import ctypes
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, Signal


@dataclass
class CommandResult:
    ok: bool
    message: str
    sensitive: bool = False
    action_text: str = ""
    payload: dict | None = None


class CommandRouter(QObject):
    """Routes commands to local handlers and flags sensitive ones."""

    confirmation_needed = Signal(CommandResult)
    command_done = Signal(CommandResult)

    def __init__(
        self,
        project_root: str | None = None,
        parent=None,
        permission_check=None,
    ) -> None:
        super().__init__(parent)
        self._project_root = Path(project_root) if project_root else Path.cwd()
        # Optional callable: permission_key -> bool. Default: allow all.
        self._permission_check = permission_check or (lambda key: True)

    def set_permission_check(self, check_callable) -> None:
        """Set or replace the permission check callable.

        The callable should accept a permission key string and return bool.
        """
        self._permission_check = check_callable

        self._safe_handlers: list[tuple[tuple[str, ...], Callable[[str], CommandResult], str | None]] = [
            (("open", "launch", "khollo", "khol"), self._handle_open_app, "apps_access"),
            (("folder", "directory", "folder khol"), self._handle_open_folder, "files"),
            (("play", "pause", "music", "gaana"), self._handle_media, "system_control"),
            (("volume", "awaz", "sound"), self._handle_volume, "system_control"),
            (("lock", "system lock", "lock karo"), self._handle_system_lock, "system_control"),
            (("timer", "study timer", "focus timer"), self._handle_study_timer, "system_control"),
            (("project", "status", "ka status"), self._handle_project_query, "files"),
        ]

        self._sensitive_handlers: list[tuple[tuple[str, ...], Callable[[str], CommandResult], str | None]] = [
            (("delete", "hatao", "remove"), self._handle_delete, "files"),
            (("shutdown", "band karo", "shut down"), self._handle_shutdown, "system_control"),
            (("restart", "restart karo", "reboot"), self._handle_restart, "system_control"),
            (("send", "message", "email", "mail"), self._handle_send, None),
            (("settings", "system settings", "change"), self._handle_system_settings, None),
        ]

    # ------------------------------------------------------------------ routing
    def route(self, text: str) -> CommandResult | None:
        lowered = text.strip().lower()

        for keywords, handler, perm_key in self._sensitive_handlers:
            if any(kw in lowered for kw in keywords):
                if perm_key and not self._permission_check(perm_key):
                    return CommandResult(
                        False,
                        f"Yeh action ke liye {perm_key} permission zaroori hai. "
                        "Settings se enable karein.",
                    )
                result = handler(text)
                result.sensitive = True
                self.confirmation_needed.emit(result)
                return result

        for keywords, handler, perm_key in self._safe_handlers:
            if any(kw in lowered for kw in keywords):
                if perm_key and not self._permission_check(perm_key):
                    return CommandResult(
                        False,
                        f"Yeh action ke liye {perm_key} permission zaroori hai. "
                        "Settings se enable karein.",
                    )
                result = handler(text)
                self.command_done.emit(result)
                return result

        return None

    def confirm_and_execute(self, result: CommandResult) -> None:
        if result.payload and result.payload.get("handler"):
            handler = result.payload["handler"]
            try:
                handler()
                self.command_done.emit(CommandResult(
                    ok=True,
                    message=f"{result.action_text} mukammal hua.",
                ))
            except Exception as exc:
                self.command_done.emit(CommandResult(
                    ok=False,
                    message=f"Action failed: {exc}",
                ))

    # ------------------------------------------------------------------ safe handlers
    def _handle_open_app(self, text: str) -> CommandResult:
        app_map = {
            "browser": "chrome.exe",
            "chrome": "chrome.exe",
            "edge": "msedge.exe",
            "word": "winword.exe",
            "excel": "excel.exe",
            "powerpoint": "powerpnt.exe",
            "notepad": "notepad.exe",
            "calculator": "calc.exe",
            "file explorer": "explorer.exe",
        }
        for name, exe in app_map.items():
            if name in text:
                try:
                    subprocess.Popen([exe], shell=True)
                    return CommandResult(True, f"{name} khol diya.")
                except Exception as exc:
                    return CommandResult(False, f"{name} nahi khol sakta: {exc}")
        return CommandResult(False, "Koi app nahi mila jo khol saku.")

    def _handle_open_folder(self, text: str) -> CommandResult:
        folder_map = {
            "documents": str(Path.home() / "Documents"),
            "downloads": str(Path.home() / "Downloads"),
            "desktop": str(Path.home() / "Desktop"),
            "projects": str(self._project_root),
        }
        for name, path in folder_map.items():
            if name in text:
                if os.path.isdir(path):
                    subprocess.Popen(f'explorer "{path}"', shell=True)
                    return CommandResult(True, f"{name} folder khol diya.")
                return CommandResult(False, f"{name} folder nahi mila.")
        return CommandResult(False, "Koi folder specify nahi kiya.")

    def _handle_media(self, text: str) -> CommandResult:
        VK_MEDIA_PLAY_PAUSE = 0xB3
        ctypes.windll.user32.keybd_event(VK_MEDIA_PLAY_PAUSE, 0, 0, 0)
        ctypes.windll.user32.keybd_event(VK_MEDIA_PLAY_PAUSE, 0, 2, 0)
        return CommandResult(True, "Media play/pause kiya.")

    def _handle_volume(self, text: str) -> CommandResult:
        VK_VOLUME_UP = 0xAF
        VK_VOLUME_DOWN = 0xAE
        if "up" in text or "badhao" in text or "zayada" in text:
            ctypes.windll.user32.keybd_event(VK_VOLUME_UP, 0, 0, 0)
            ctypes.windll.user32.keybd_event(VK_VOLUME_UP, 0, 2, 0)
            return CommandResult(True, "Volume badha diya.")
        elif "down" in text or "kam" in text or "ghatao" in text:
            ctypes.windll.user32.keybd_event(VK_VOLUME_DOWN, 0, 0, 0)
            ctypes.windll.user32.keybd_event(VK_VOLUME_DOWN, 0, 2, 0)
            return CommandResult(True, "Volume kam kar diya.")
        return CommandResult(False, "Volume ka instruction samajh nahi aaya.")

    def _handle_system_lock(self, text: str) -> CommandResult:
        ctypes.windll.user32.LockWorkStation()
        return CommandResult(True, "System lock kar diya.")

    def _handle_study_timer(self, text: str) -> CommandResult:
        import threading

        def _notify() -> None:
            ctypes.windll.user32.MessageBoxW(
                0, "Study timer khatam hua! Break le lo.", "Eman Timer", 0x40
            )

        minutes = 25
        for word in text.split():
            if word.isdigit():
                minutes = int(word)
                break
        threading.Timer(minutes * 60, _notify).start()
        return CommandResult(True, f"{minutes} minute ka study timer shuru kar diya.")

    def _handle_project_query(self, text: str) -> CommandResult:
        keywords = ("status", "progress", "kaise hai", "kya hai")
        found = []
        try:
            for file_path in self._project_root.rglob("*"):
                if file_path.is_file() and file_path.suffix.lower() in (
                    ".md", ".txt", ".py", ".json"
                ):
                    try:
                        content = file_path.read_text(encoding="utf-8", errors="ignore")
                    except Exception:
                        continue
                    if any(kw in content.lower() for kw in keywords):
                        found.append(file_path.name)
                        if len(found) >= 5:
                            break
        except Exception as exc:
            return CommandResult(False, f"Project files search karne mein masla: {exc}")

        if found:
            files_list = ", ".join(found)
            return CommandResult(
                True,
                f"Project files mein status mila: {files_list}. "
                "Details ke liye main file khol sakta hoon.",
            )
        return CommandResult(
            True,
            "Project kisi note ya file mein status nahi mila. "
            "Kya main kuch naya banana shuru karun?",
        )

    # ------------------------------------------------------------------ sensitive handlers
    def _handle_delete(self, text: str) -> CommandResult:
        target = "selected item"
        for word in ("folder", "file", "document"):
            if word in text:
                target = word
                break
        return CommandResult(
            False,
            "",
            sensitive=True,
            action_text=f"{target} delete karna",
            payload={"handler": lambda: self._do_delete(text)},
        )

    def _handle_shutdown(self, text: str) -> CommandResult:
        return CommandResult(
            False,
            "",
            sensitive=True,
            action_text="System shutdown karna",
            payload={"handler": lambda: self._do_shutdown()},
        )

    def _handle_restart(self, text: str) -> CommandResult:
        return CommandResult(
            False,
            "",
            sensitive=True,
            action_text="System restart karna",
            payload={"handler": lambda: self._do_restart()},
        )

    def _handle_send(self, text: str) -> CommandResult:
        target = "message/email"
        if "email" in text or "mail" in text:
            target = "email"
        elif "message" in text:
            target = "message"
        return CommandResult(
            False,
            "",
            sensitive=True,
            action_text=f"{target} bhejna",
            payload={"handler": lambda: self._do_send(text)},
        )

    def _handle_system_settings(self, text: str) -> CommandResult:
        return CommandResult(
            False,
            "",
            sensitive=True,
            action_text="System settings change karna",
            payload={"handler": lambda: self._do_settings()},
        )

    # ------------------------------------------------------------------ destructive executions
    def _do_delete(self, text: str) -> None:
        raise NotImplementedError(
            "Delete requires an explicit file path selection."
        )

    def _do_shutdown(self) -> None:
        subprocess.run(["shutdown", "/s", "/t", "60"], shell=False)

    def _do_restart(self) -> None:
        subprocess.run(["shutdown", "/r", "/t", "60"], shell=False)

    def _do_send(self, text: str) -> None:
        raise NotImplementedError(
            "Send requires a configured messaging backend."
        )

    def _do_settings(self) -> None:
        subprocess.Popen("start ms-settings:", shell=True)