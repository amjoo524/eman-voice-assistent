"""Styled accent buttons used across the Eman UI."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QPushButton


class AccentButton(QPushButton):
    """Primary button: glowing cyan/teal fill on dark slate."""

    def __init__(self, text: str = "", parent=None) -> None:
        super().__init__(text, parent)
        self.setCursor(Qt.PointingHandCursor)
        self.setObjectName("accentButton")
        self.setFixedHeight(34)
        self._apply_style()

    def _apply_style(self) -> None:
        self.setStyleSheet(
            """
            QPushButton#accentButton {
                background: #00F5D4;
                color: #0B132B;
                border: none;
                border-radius: 10px;
                font-weight: 700;
                font-size: 13px;
            }
            QPushButton#accentButton:hover {
                background: #00D9B3;
            }
            QPushButton#accentButton:pressed {
                background: #00BFA3;
            }
            QPushButton#accentButton:disabled {
                background: #2E3A5C;
                color: #64748B;
            }
            """
        )


class GhostButton(QPushButton):
    """Secondary button: transparent with a subtle border."""

    def __init__(self, text: str = "", parent=None) -> None:
        super().__init__(text, parent)
        self.setCursor(Qt.PointingHandCursor)
        self.setObjectName("ghostButton")
        self.setFixedHeight(34)
        self._apply_style()

    def _apply_style(self) -> None:
        self.setStyleSheet(
            """
            QPushButton#ghostButton {
                background: transparent;
                color: #E8EEF7;
                border: 1px solid #2E3A5C;
                border-radius: 10px;
                font-weight: 600;
                font-size: 13px;
            }
            QPushButton#ghostButton:hover {
                border-color: #00F5D4;
                color: #00F5D4;
            }
            QPushButton#ghostButton:pressed {
                background: #16213E;
            }
            QPushButton#ghostButton:disabled {
                color: #64748B;
                border-color: #2E3A5C;
            }
            """
        )
