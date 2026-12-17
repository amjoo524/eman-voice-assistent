"""Subtle non-intrusive offline banner for Eman (zero emojis)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ui.icons import get_icon, get_pixmap


class OfflineBanner(QWidget):
    """A slim banner explaining which offline commands still work."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("offlineBanner")
        self.setVisible(False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(4)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)

        self._icon = QLabel()
        self._icon.setFixedSize(16, 16)
        self._icon.setPixmap(get_pixmap("warning_shield", color="#EF4444", size=16))
        self._icon.setStyleSheet("background: transparent;")

        self._message = QLabel(
            "Internet nahi hai. Local commands kaam kar rahe hain: "
            "mic on/off, language switch, volume control, PC commands."
        )
        self._message.setStyleSheet(
            "color: #E8EEF7; font-size: 11px; background: transparent;"
        )
        self._message.setWordWrap(True)

        self._dismiss = QPushButton()
        self._dismiss.setIcon(get_icon("close", color="#94A3B8", size=14))
        self._dismiss.setFixedSize(22, 22)
        self._dismiss.setCursor(Qt.CursorShape.PointingHandCursor)
        self._dismiss.setStyleSheet(
            "QPushButton { background: transparent; border: none; border-radius: 11px; }"
            "QPushButton:hover { background: #1B264F; }"
        )
        self._dismiss.clicked.connect(self.hide)

        row.addWidget(self._icon)
        row.addWidget(self._message, stretch=1)
        row.addWidget(self._dismiss)
        layout.addLayout(row)

    def show_banner(self) -> None:
        self.setVisible(True)

    def hide_banner(self) -> None:
        self.setVisible(False)
