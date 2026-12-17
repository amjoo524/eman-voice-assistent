"""Reusable 60fps QPainter OrbWidget for Eman AI Assistant."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

from eman_ui.core.state_machine import AssistantState, STATE_LABELS
from eman_ui.theme.theme import COLORS


class OrbWidget(QWidget):
    """Animated QPainter orb supporting Idle, Listening, Thinking, Speaking, Error."""

    def __init__(
        self,
        size: int = 112,
        show_labels: bool = False,
        fixed_state: AssistantState | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._orb_size = size
        self._show_labels = show_labels
        self._fixed_state = fixed_state
        self._state = fixed_state or AssistantState.LISTENING
        self._audio_level = 0.25
        self._tick = 0

        total_h = size + (54 if show_labels else 0)
        self.setFixedSize(max(size, 150) if show_labels else size, total_h)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self._timer = QTimer(self)
        self._timer.setInterval(16)  # ~60 fps
        self._timer.timeout.connect(self._on_tick)
        self._timer.start()

    def set_state(self, state: AssistantState) -> None:
        if self._fixed_state is not None:
            return
        self._state = state
        self.update()

    def set_audio_level(self, level: float) -> None:
        self._audio_level = max(0.0, min(1.0, float(level)))

    def _on_tick(self) -> None:
        self._tick += 1
        self.update()

    def _state_color(self) -> QColor:
        return QColor(
            {
                AssistantState.IDLE: COLORS.IDLE_SLATE,
                AssistantState.LISTENING: COLORS.LISTENING_TEAL,
                AssistantState.THINKING: COLORS.THINKING_PURPLE,
                AssistantState.SPEAKING: COLORS.SPEAKING_GREEN,
                AssistantState.ERROR: COLORS.DANGER_RED,
            }[self._state]
        )

    def paintEvent(self, event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w = self.width()
        cx = w / 2.0
        cy = self._orb_size / 2.0
        r = self._orb_size * 0.30
        color = self._state_color()

        t = self._tick * 0.05
        breath = 0.5 + 0.5 * math.sin(t * 0.9)
        lvl = self._audio_level if self._fixed_state is None else (0.5 + 0.4 * math.sin(t * 1.6))

        # Outer radial glow
        if self._state is AssistantState.LISTENING:
            glow_r = r * (1.55 + 0.40 * lvl)
        elif self._state is AssistantState.SPEAKING:
            glow_r = r * (1.55 + 0.35 * lvl)
        elif self._state is AssistantState.IDLE:
            glow_r = r * (1.45 + 0.18 * breath)
        else:
            glow_r = r * 1.55

        glow = QRadialGradient(QPointF(cx, cy), glow_r)
        glow.setColorAt(0.0, QColor(color.red(), color.green(), color.blue(), 110))
        glow.setColorAt(0.55, QColor(color.red(), color.green(), color.blue(), 55))
        glow.setColorAt(1.0, QColor(color.red(), color.green(), color.blue(), 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawEllipse(QPointF(cx, cy), glow_r, glow_r)

        if self._state is AssistantState.IDLE:
            self._draw_ring(p, cx, cy, r * (0.95 + 0.05 * breath), color, 4.0)
        elif self._state is AssistantState.LISTENING:
            self._draw_ring(p, cx, cy, r * (0.95 + 0.10 * lvl), color, 5.0)
        elif self._state is AssistantState.THINKING:
            self._draw_thinking_dots(p, cx, cy, r, color, t)
        elif self._state is AssistantState.SPEAKING:
            self._draw_speaking_wave(p, cx, cy, r, color, lvl, t)
        elif self._state is AssistantState.ERROR:
            self._draw_ring(p, cx, cy, r * (0.95 + 0.06 * breath), color, 5.0)

        if self._show_labels:
            title, caption = STATE_LABELS[self._state]
            p.setPen(QColor(COLORS.TEXT))
            font = p.font()
            font.setPointSize(11)
            font.setBold(True)
            p.setFont(font)
            p.drawText(
                QRectF(0, self._orb_size + 4, w, 22),
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
                title,
            )
            p.setPen(QColor(COLORS.TEXT_MUTED))
            font.setPointSize(9)
            font.setBold(False)
            p.setFont(font)
            p.drawText(
                QRectF(0, self._orb_size + 26, w, 22),
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
                caption,
            )

    def _draw_ring(self, p: QPainter, cx: float, cy: float, r: float, color: QColor, width: float) -> None:
        inner = QRadialGradient(QPointF(cx, cy), r)
        inner.setColorAt(0.0, QColor(color.red(), color.green(), color.blue(), 22))
        inner.setColorAt(0.82, QColor(color.red(), color.green(), color.blue(), 45))
        inner.setColorAt(1.0, QColor(color.red(), color.green(), color.blue(), 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(inner)
        p.drawEllipse(QPointF(cx, cy), r, r)

        p.setPen(QPen(color, width))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(cx, cy), r, r)

    def _draw_thinking_dots(self, p: QPainter, cx: float, cy: float, r: float, color: QColor, t: float) -> None:
        count = 14
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(count):
            angle = t * 1.1 + (2.0 * math.pi * i) / count
            px = cx + r * math.cos(angle)
            py = cy + r * math.sin(angle)
            alpha = int(90 + 165 * (0.5 + 0.5 * math.sin(angle - t * 2.0)))
            dot_r = 2.0 + 2.0 * (0.5 + 0.5 * math.sin(angle - t * 2.0))
            p.setBrush(QColor(color.red(), color.green(), color.blue(), alpha))
            p.drawEllipse(QPointF(px, py), dot_r, dot_r)

    def _draw_speaking_wave(
        self, p: QPainter, cx: float, cy: float, r: float, color: QColor, lvl: float, t: float
    ) -> None:
        # Side waveform bars pulsing with audio level
        p.setPen(Qt.PenStyle.NoPen)
        for side in (-1, 1):
            for idx in range(5):
                bx = cx + side * (r * 1.08 + idx * 5.0)
                amp = (0.35 + 0.65 * lvl) * math.exp(-idx * 0.25)
                bh = max(4.0, r * 0.85 * amp * (0.65 + 0.35 * math.sin(t * 3.0 + idx)))
                p.setBrush(QColor(color.red(), color.green(), color.blue(), int(220 - idx * 35)))
                p.drawRoundedRect(QRectF(bx - 1.5, cy - bh / 2.0, 3.0, bh), 1.5, 1.5)

        self._draw_ring(p, cx, cy, r * (0.94 + 0.06 * lvl), color, 4.5)
