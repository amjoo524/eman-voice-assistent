"""Lightweight chime sounds for Eman.

Uses the Windows ``winsound`` stdlib (no external dependencies). Chimes play
on a background QThread so they never block the UI thread.
"""

from __future__ import annotations

from PySide6.QtCore import QThread

try:
    import winsound
except Exception:  # pragma: no cover - non-Windows fallback
    winsound = None


def _beep(freq: int, ms: int) -> None:
    if winsound is not None:
        try:
            winsound.Beep(freq, ms)
        except Exception:
            pass


def play_listen_start() -> None:
    """Subtle rising double chime when listening begins."""
    _beep(880, 90)   # A5
    _beep(1047, 110)  # C6


def play_listen_stop() -> None:
    """Subtle falling double chime when listening ends."""
    _beep(1047, 90)   # C6
    _beep(880, 120)   # A5


class ChimePlayer(QThread):
    """Fire-and-forget chime player on a worker thread."""

    def __init__(self, kind: str, parent=None) -> None:
        super().__init__(parent)
        self._kind = kind

    def run(self) -> None:  # type: ignore[override]
        if self._kind == "start":
            play_listen_start()
        elif self._kind == "stop":
            play_listen_stop()
