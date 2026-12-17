"""Application entry point for Eman UI."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from app.main_window import MainWindow
from theme.theme import load_fonts, load_stylesheet

BASE_DIR = Path(__file__).resolve().parent
ASSETS_DIR = BASE_DIR / "assets"


def main() -> int:
    app = QApplication(sys.argv)
    load_fonts(ASSETS_DIR / "fonts")
    qss = load_stylesheet(BASE_DIR / "theme" / "stylesheet.qss")
    if qss:
        app.setStyleSheet(qss)

    win = MainWindow(ASSETS_DIR)
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
