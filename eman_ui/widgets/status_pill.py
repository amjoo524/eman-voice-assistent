"""Rounded status pill below the center hologram frame."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

from core.state_machine import AssistantState
from core.strings_en import tr_key
from theme.theme import Colors, app_font, qcolor
from widgets.icons import svg_icon


class StatusPill(QWidget):
    """Displays mic toggle, plain state text, and power reset button."""

    mic_clicked = Signal()
    power_clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._state = AssistantState.READY
        self._hands_free_active = False
        self.setFixedSize(360, 56)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 6, 16, 6)
        layout.setSpacing(12)

        self._mic_btn = QPushButton(self)
        self._mic_btn.setFixedSize(36, 36)
        self._mic_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._mic_btn.setIcon(svg_icon("mic", Colors.CYAN, size=22))
        self._mic_btn.setIconSize(self._mic_btn.size() * 0.7)
        self._mic_btn.setStyleSheet("border: none; background: transparent;")
        self._mic_btn.clicked.connect(self.mic_clicked.emit)
        layout.addWidget(self._mic_btn)

        self._label = QLabel(tr_key(self._state.string_key), self)
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._label.setFont(app_font(18))
        layout.addWidget(self._label, stretch=1)

        # Vertical divider
        divider = QWidget(self)
        divider.setFixedSize(1, 26)
        divider.setStyleSheet(f"background-color: {Colors.BORDER_DIM};")
        layout.addWidget(divider)

        self._power_btn = QPushButton(self)
        self._power_btn.setFixedSize(36, 36)
        self._power_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._power_btn.setIcon(svg_icon("power", Colors.CYAN, size=22))
        self._power_btn.setIconSize(self._power_btn.size() * 0.7)
        self._power_btn.setStyleSheet("border: none; background: transparent;")
        self._power_btn.clicked.connect(self.power_clicked.emit)
        layout.addWidget(self._power_btn)

    def set_hands_free(self, active: bool) -> None:
        """Show 'Say Eman' when READY and hands-free is active."""
        self._hands_free_active = active
        self.set_state(self._state)

    def set_state(self, state: AssistantState) -> None:
        """Update state text and subtle border accent."""
        self._state = state
        if state == AssistantState.READY and self._hands_free_active:
            self._label.setText(tr_key("handsfree.say_eman"))
        else:
            self._label.setText(tr_key(state.string_key))
        if state == AssistantState.ERROR:
            self._label.setStyleSheet(f"color: {Colors.RED};")
            self._mic_btn.setIcon(svg_icon("mic", Colors.RED, size=22))
        else:
            self._label.setStyleSheet(f"color: {Colors.TEXT};")
            self._mic_btn.setIcon(svg_icon("mic", Colors.CYAN, size=22))
        self.update()

    def paintEvent(self, event: object) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(2.0, 2.0, -2.0, -2.0)
        r = rect.height() / 2.0

        accent = Colors.RED if self._state == AssistantState.ERROR else Colors.CYAN
        painter.setBrush(qcolor(Colors.SURFACE, 215))
        painter.setPen(QPen(qcolor(accent, 65), 4.5))
        painter.drawRoundedRect(rect, r, r)
        painter.setPen(QPen(qcolor(accent, 215), 1.5))
        painter.drawRoundedRect(rect, r, r)
        painter.end()
