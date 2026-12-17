"""Global hotkey registration for Windows using the native Win32 API.

Registers a system-wide hotkey (default Ctrl+Shift+E) that wakes/expands
Eman's Floating Card from anywhere on the desktop. The implementation uses
user32.RegisterHotKey directly so no third-party keyboard hook library is
required, and Ctrl+Shift+E does not collide with standard Windows shortcuts
(Win+E opens Explorer; Ctrl+Shift+E is unassigned by default).
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, Qt, Signal
from PySide6.QtWidgets import QWidget

user32 = ctypes.windll.user32

WM_HOTKEY = 0x0312

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008

VK_MAP: dict[str, int] = {
    "0": 0x30, "1": 0x31, "2": 0x32, "3": 0x33, "4": 0x34,
    "5": 0x35, "6": 0x36, "7": 0x37, "8": 0x38, "9": 0x39,
    "A": 0x41, "B": 0x42, "C": 0x43, "D": 0x44, "E": 0x45,
    "F": 0x46, "G": 0x47, "H": 0x48, "I": 0x49, "J": 0x4A,
    "K": 0x4B, "L": 0x4C, "M": 0x4D, "N": 0x4E, "O": 0x4F,
    "P": 0x50, "Q": 0x51, "R": 0x52, "S": 0x53, "T": 0x54,
    "U": 0x55, "V": 0x56, "W": 0x57, "X": 0x58, "Y": 0x59,
    "Z": 0x5A,
    "F1": 0x70, "F2": 0x71, "F3": 0x72, "F4": 0x73, "F5": 0x74,
    "F6": 0x75, "F7": 0x76, "F8": 0x77, "F9": 0x78, "F10": 0x79,
    "F11": 0x7A, "F12": 0x7B,
    "SPACE": 0x20, "ESC": 0x1B, "TAB": 0x09, "ENTER": 0x0D,
    "BACKSPACE": 0x08,
}

MODIFIER_MAP: dict[str, int] = {
    "ctrl": MOD_CONTROL,
    "control": MOD_CONTROL,
    "shift": MOD_SHIFT,
    "alt": MOD_ALT,
    "win": MOD_WIN,
    "cmd": MOD_WIN,
}

HOTKEY_ID = 0xE001  # application-local hotkey id (unlikely to collide)


class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM),
        ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD),
        ("pt", wintypes.POINT),
    ]


def parse_hotkey(hotkey_text: str) -> tuple[int, int]:
    """Parse a human-readable hotkey string like "Ctrl+Shift+E".

    Returns (modifiers_flags, virtual_key_code). Raises ValueError on
    malformed input so callers can fall back to the default.
    """
    modifiers = 0
    vk: int | None = None
    parts = [part.strip() for part in hotkey_text.split("+") if part.strip()]
    if not parts:
        raise ValueError("empty hotkey")
    for part in parts:
        lowered = part.lower()
        if lowered in MODIFIER_MAP:
            modifiers |= MODIFIER_MAP[lowered]
        else:
            key = part.upper()
            if key in VK_MAP:
                vk = VK_MAP[key]
            elif len(key) == 1 and key.isalnum():
                vk = ord(key)
            else:
                raise ValueError(f"unrecognised key: {part}")
    if vk is None:
        raise ValueError("no key specified")
    return modifiers, vk


class GlobalHotKeyFilter(QAbstractNativeEventFilter):
    """Filters native Windows messages and forwards WM_HOTKEY."""

    def __init__(self, on_hotkey) -> None:
        super().__init__()
        self._on_hotkey = on_hotkey

    def nativeEventFilter(self, event_type: bytes, message: int):  # type: ignore[override]
        if event_type == b"windows_generic_MSG":
            msg = ctypes.cast(int(message), ctypes.POINTER(MSG)).contents
            if msg.message == WM_HOTKEY:
                self._on_hotkey(int(msg.wParam))
                return True, 0
        return False, 0


class HotkeyManager(QObject):
    """Registers/unregisters the global hotkey and notifies on activation."""

    activated = Signal()

    def __init__(self, app, hotkey_text: str = "Ctrl+Shift+E") -> None:
        super().__init__()
        self._app = app
        self._filter = GlobalHotKeyFilter(self._on_native_hotkey)
        self._app.installNativeEventFilter(self._filter)

        # Hidden native message sink so RegisterHotKey always has a valid HWND
        # even before any top-level window is created.
        self._sink = QWidget()
        self._sink.setAttribute(Qt.WA_TransparentForMouseEvents, True)  # type: ignore[attr-defined]
        self._sink_hwnd = int(self._sink.winId())

        self._modifiers = 0
        self._vk = 0
        self._registered = False
        self.set_hotkey(hotkey_text)

    # ------------------------------------------------------------------ public
    def set_hotkey(self, hotkey_text: str) -> bool:
        """Parse and register a new hotkey string. Returns True on success."""
        self.unregister()
        try:
            modifiers, vk = parse_hotkey(hotkey_text)
        except ValueError:
            return False
        self._modifiers = modifiers
        self._vk = vk
        return self.register()

    def register(self) -> bool:
        if self._registered:
            return True
        ok = bool(
            user32.RegisterHotKey(
                wintypes.HWND(self._sink_hwnd),
                HOTKEY_ID,
                wintypes.UINT(self._modifiers),
                wintypes.UINT(self._vk),
            )
        )
        self._registered = ok
        return ok

    def unregister(self) -> None:
        if self._registered:
            user32.UnregisterHotKey(wintypes.HWND(self._sink_hwnd), HOTKEY_ID)
            self._registered = False

    def current_hotkey(self) -> str:
        """Return a displayable representation of the registered hotkey."""
        names = []
        if self._modifiers & MOD_CONTROL:
            names.append("Ctrl")
        if self._modifiers & MOD_SHIFT:
            names.append("Shift")
        if self._modifiers & MOD_ALT:
            names.append("Alt")
        if self._modifiers & MOD_WIN:
            names.append("Win")
        for name, cand_vk in VK_MAP.items():
            if cand_vk == self._vk:
                names.append(name.title())
                break
        else:
            names.append(chr(self._vk))
        return "+".join(names) if names else "None"

    # ------------------------------------------------------------------ internal
    def _on_native_hotkey(self, hotkey_id: int) -> None:
        if hotkey_id == HOTKEY_ID:
            self.activated.emit()
