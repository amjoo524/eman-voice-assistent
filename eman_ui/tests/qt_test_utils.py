"""Shared deterministic Qt test lifecycle helpers (single QApplication, clean teardown)."""

from __future__ import annotations

import gc
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import QApplication, QWidget


def ensure_qt_app() -> QApplication:
    """Return the single process-wide offscreen QApplication instance."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    return QApplication.instance() or QApplication([])


def close_widget(widget: QWidget) -> None:
    """Deterministically close and schedule deletion for a standalone QWidget."""
    app = QApplication.instance()
    try:
        widget.close()
        widget.deleteLater()
    finally:
        if app is not None:
            app.processEvents()


def close_main_window(win: QWidget, wait_ms: int = 1500) -> None:
    """Deterministically close MainWindow, flush Qt events, and wait for QThreadPool."""
    app = QApplication.instance()
    try:
        win.close()
        win.deleteLater()
        if app is not None:
            app.processEvents()
        QThreadPool.globalInstance().waitForDone(wait_ms)
        if app is not None:
            app.processEvents()
    finally:
        gc.collect()
