"""Network connectivity monitor for Eman.

Runs on a background QThread and periodically checks whether the machine
can reach the internet. Emits online/offline signals so the UI can show a
subtle banner and adapt behaviour (e.g. disable cloud-dependent features
and point the user at local PC commands).
"""

from __future__ import annotations

import socket
import time

from PySide6.QtCore import QThread, Signal


class NetworkMonitor(QThread):
    """Pings a reliable host on a background thread to detect connectivity."""

    online = Signal()
    offline = Signal()

    def __init__(self, check_interval: float = 5.0, host: str = "8.8.8.8",
                 port: int = 53, timeout: float = 2.0, parent=None) -> None:
        super().__init__(parent)
        self._check_interval = check_interval
        self._host = host
        self._port = port
        self._timeout = timeout
        self._running = True
        self._last_online: bool | None = None

    # ------------------------------------------------------------------ thread
    def run(self) -> None:  # type: ignore[override]
        while self._running:
            is_online = self._check_once()
            if self._last_online is None:
                self._last_online = is_online
            elif is_online != self._last_online:
                self._last_online = is_online
                if is_online:
                    self.online.emit()
                else:
                    self.offline.emit()
            time.sleep(self._check_interval)

    def stop(self) -> None:
        self._running = False
        self.wait()

    # ------------------------------------------------------------------ checks
    def _check_once(self) -> bool:
        try:
            with socket.create_connection((self._host, self._port),
                                          timeout=self._timeout):
                return True
        except OSError:
            return False

    def is_online(self) -> bool:
        return bool(self._last_online) if self._last_online is not None else False
