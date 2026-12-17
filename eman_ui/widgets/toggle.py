"""Animated pill toggle switch matching Image 1."""

from __future__ import annotations

from PySide6.QtCore import QPropertyAnimation, QRectF, Qt, Property, Signal
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QWidget

from theme.theme import Colors, qcolor


class ToggleSwitch(QAbstractButton):
    """Custom painted pill toggle switch with keyboard focus ring."""

    toggled_changed = Signal(bool)

    def __init__(self, checked: bool = True, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setFixedSize(46, 24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self._thumb_pos = 1.0 if checked else 0.0
        self._anim = QPropertyAnimation(self, b"thumbPos", self)
        self._anim.setDuration(160)

        self.toggled.connect(self._on_toggled)

    def _get_thumb_pos(self) -> float:
        return self._thumb_pos

    def _set_thumb_pos(self, val: float) -> None:
        self._thumb_pos = val
        self.update()

    thumbPos = Property(float, _get_thumb_pos, _set_thumb_pos)

    def _on_toggled(self, checked: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._thumb_pos)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()
        self.toggled_changed.emit(checked)

    def set_checked_silent(self, checked: bool) -> None:
        """Update checked state without emitting toggled_changed."""
        self.blockSignals(True)
        self.setChecked(checked)
        self._thumb_pos = 1.0 if checked else 0.0
        self.blockSignals(False)
        self.update()

    def paintEvent(self, event: object) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        r = rect.height() / 2.0

        if self.isChecked():
            painter.setBrush(qcolor(Colors.CYAN, 235))
            border_color = qcolor(Colors.CYAN, 255)
        else:
            painter.setBrush(qcolor(Colors.BORDER_DIM, 230))
            border_color = qcolor(Colors.MUTED, 140)

        if self.hasFocus():
            painter.setPen(QPen(qcolor(Colors.TEXT, 220), 2.0))
        else:
            painter.setPen(QPen(border_color, 1.2))
        painter.drawRoundedRect(rect, r, r)

        # Thumb
        margin = 3.5
        thumb_d = rect.height() - margin * 2.0
        x_min = rect.left() + margin
        x_max = rect.right() - margin - thumb_d
        tx = x_min + (x_max - x_min) * self._thumb_pos
        ty = rect.top() + margin

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(qcolor(Colors.TEXT, 255))
        painter.drawEllipse(QRectF(tx, ty, thumb_d, thumb_d))
        painter.end()
