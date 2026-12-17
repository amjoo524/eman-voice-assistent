"""Connectivity status chip: QPainter glowing dot + label (zero emojis)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget


class _StatusDot(QWidget):
    """Crisp vector glowing status indicator dot."""

    def __init__(self, color: str = "#00F5D4", parent=None) -> None:
        super().__init__(parent)
        self._color = QColor(color)
        self.setFixedSize(10, 10)

    def set_color(self, color: str) -> None:
        self._color = QColor(color)
        self.update()

    def paintEvent(self, event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self._color.red(), self._color.green(), self._color.blue(), 80))
        p.drawEllipse(0, 0, 10, 10)
        p.setBrush(self._color)
        p.drawEllipse(2, 2, 6, 6)


class StatusChip(QWidget):
    """Small pill-shaped chip showing the assistant connectivity status."""

    STATUS_COLORS = {
        "Online": "#00F5D4",
        "Offline": "#EF4444",
        "Connecting": "#F59E0B",
        "Error": "#EF4444",
    }

    def __init__(self, status: str = "Online", parent=None) -> None:
        super().__init__(parent)
        self._status = status

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 4, 10, 4)
        layout.setSpacing(6)

        self._dot = _StatusDot(self.STATUS_COLORS.get(status, "#00F5D4"))
        self._label = QLabel(status)
        self._label.setObjectName("statusLabel")

        layout.addWidget(self._dot)
        layout.addWidget(self._label)

        self.setObjectName("statusChip")
        self.setFixedHeight(26)
        self._apply_style()

    def set_status(self, status: str) -> None:
        self._status = status
        self._label.setText(status)
        self._apply_style()

    def status(self) -> str:
        return self._status

    def _apply_style(self) -> None:
        color = self.STATUS_COLORS.get(self._status, "#00F5D4")
        self._dot.set_color(color)
        self.setStyleSheet(
            f"QWidget#statusChip {{ background: rgba(19, 28, 56, 0.85); "
            f"border: 1px solid {color}55; border-radius: 13px; }}"
            f"QLabel#statusLabel {{ color: {color}; font-size: 11px; font-weight: 600; background: transparent; }}"
        )
