"""Quick internet connectivity check for Auto mode using neutral hosts."""

from __future__ import annotations

import socket
from typing import Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal


def is_internet_reachable(timeout_sec: float = 3.0) -> bool:
    """Return True if a fast TCP connection to a neutral public host succeeds."""
    for host, port in (("1.1.1.1", 443), ("8.8.8.8", 443)):
        try:
            with socket.create_connection((host, port), timeout=timeout_sec):
                return True
        except OSError:
            continue
    return False


class _ProbeSignals(QObject):
    done = Signal(bool)


class _ProbeWorker(QRunnable):
    def __init__(self, timeout_sec: float) -> None:
        super().__init__()
        self._timeout = timeout_sec
        self.signals = _ProbeSignals()

    def run(self) -> None:
        self.signals.done.emit(is_internet_reachable(self._timeout))


_ACTIVE_PROBES: list[_ProbeWorker] = []


def check_internet_async(callback: Callable[[bool], None], timeout_sec: float = 3.0) -> None:
    """Run is_internet_reachable on a background thread and invoke callback on UI thread."""
    worker = _ProbeWorker(timeout_sec)
    _ACTIVE_PROBES.append(worker)

    def _finish(ok: bool, w: _ProbeWorker = worker) -> None:
        if w in _ACTIVE_PROBES:
            _ACTIVE_PROBES.remove(w)
        callback(ok)

    worker.signals.done.connect(_finish)
    QThreadPool.globalInstance().start(worker)
