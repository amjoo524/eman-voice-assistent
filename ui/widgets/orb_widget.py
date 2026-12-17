"""Animated organic Voice Orb widget: QPainter + QPropertyAnimation driven by StateMachine.

Renders five assistant states with smooth QRadialGradient, particle glows,
and sine-wave voice ripples:
  IDLE       - soft slow breathing pulse, cyan/slate glow
  LISTENING  - dynamic sine-wave voice ripples, bright cyan (#00F5D4)
  THINKING   - rotating dual-arc + orbiting particles, purple (#7928CA) & cyan
  SPEAKING   - waveform-reactive emerald rings & ripples (#10B981)
  ERROR      - soft red alert pulse (#EF4444)
"""

from __future__ import annotations

import math

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QPointF,
    QPropertyAnimation,
    QRectF,
    Qt,
)
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

from core.state_machine import AssistantState

STATE_COLORS = {
    AssistantState.IDLE: "#00F5D4",
    AssistantState.LISTENING: "#00F5D4",
    AssistantState.THINKING: "#7928CA",
    AssistantState.SPEAKING: "#10B981",
    AssistantState.ERROR: "#EF4444",
}


class OrbWidget(QWidget):
    """Animated organic orb graphic bound to a StateMachine."""

    def __init__(self, state_machine, size: int = 84, show_text: bool = False, parent=None) -> None:
        super().__init__(parent)
        self._fsm = state_machine
        self._show_text = show_text

        self._state = AssistantState.IDLE
        self._audio_level = 0.0
        self._breath = 0.0
        self._phase = 0.0

        self.setFixedSize(size, size + (26 if show_text else 0))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        # Gentle breathing / pulse animation
        self._breath_anim = QPropertyAnimation(self, b"breath", self)
        self._breath_anim.setStartValue(0.0)
        self._breath_anim.setEndValue(1.0)
        self._breath_anim.setDuration(2600)
        self._breath_anim.setEasingCurve(QEasingCurve.Type.InOutSine)
        self._breath_anim.setLoopCount(-1)

        # Continuous phase animation (wave ripples & thinking rotation)
        self._phase_anim = QPropertyAnimation(self, b"phase", self)
        self._phase_anim.setStartValue(0.0)
        self._phase_anim.setEndValue(360.0)
        self._phase_anim.setDuration(2200)
        self._phase_anim.setLoopCount(-1)

        self._fsm.stateChanged.connect(self._on_state_changed)
        self._fsm.audioLevelChanged.connect(self._on_audio_level)
        self._on_state_changed(self._fsm.state, self._fsm.state)

    # ------------------------------------------------------------------ Qt properties
    def _get_breath(self) -> float:
        return self._breath

    def _set_breath(self, val: float) -> None:
        self._breath = float(val)
        self.update()

    breath = Property(float, _get_breath, _set_breath)

    def _get_phase(self) -> float:
        return self._phase

    def _set_phase(self, val: float) -> None:
        self._phase = float(val)
        self.update()

    phase = Property(float, _get_phase, _set_phase)

    def _get_audio_level(self) -> float:
        return self._audio_level

    def _set_audio_level(self, val: float) -> None:
        self._audio_level = max(0.0, min(1.0, float(val)))
        self.update()

    audioLevel = Property(float, _get_audio_level, _set_audio_level)

    # ------------------------------------------------------------------ state hooks
    def _on_state_changed(self, new: AssistantState, _old: AssistantState) -> None:
        self._state = new
        self._breath_anim.stop()
        self._phase_anim.stop()

        if new is AssistantState.IDLE:
            self._breath_anim.setDuration(2800)
            self._breath_anim.start()
        elif new is AssistantState.LISTENING:
            self._breath_anim.setDuration(1100)
            self._breath_anim.start()
            self._phase_anim.setDuration(1400)
            self._phase_anim.start()
        elif new is AssistantState.THINKING:
            self._phase_anim.setDuration(1600)
            self._phase_anim.start()
        elif new is AssistantState.SPEAKING:
            self._breath_anim.setDuration(900)
            self._breath_anim.start()
            self._phase_anim.setDuration(1100)
            self._phase_anim.start()
        elif new is AssistantState.ERROR:
            self._breath_anim.setDuration(750)
            self._breath_anim.start()

        self.update()

    def _on_audio_level(self, level: float) -> None:
        self._set_audio_level(level)

    # ------------------------------------------------------------------ painting
    def _color(self) -> QColor:
        return QColor(STATE_COLORS.get(self._state, "#00F5D4"))

    def paintEvent(self, event) -> None:  # type: ignore[override]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = self.rect()
        cx = rect.width() / 2.0
        cy = (rect.height() - (24 if self._show_text else 0)) / 2.0
        base = min(cx, cy) * 0.54
        if base < 8:
            base = 8.0

        color = self._color()
        breath_wave = 0.5 - 0.5 * math.cos(self._breath * 2.0 * math.pi)
        reactive = max(breath_wave, self._audio_level)

        # Outer ambient halo
        halo_r = base * (1.45 + 0.35 * reactive)
        halo = QRadialGradient(QPointF(cx, cy), halo_r)
        halo.setColorAt(0.0, QColor(color.red(), color.green(), color.blue(), int(95 + 65 * reactive)))
        halo.setColorAt(0.55, QColor(color.red(), color.green(), color.blue(), int(32 + 25 * reactive)))
        halo.setColorAt(1.0, QColor(color.red(), color.green(), color.blue(), 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(halo)
        painter.drawEllipse(QPointF(cx, cy), halo_r, halo_r)

        if self._state is AssistantState.IDLE:
            self._draw_idle(painter, cx, cy, base, color, breath_wave)
        elif self._state is AssistantState.LISTENING:
            self._draw_listening(painter, cx, cy, base, color, reactive)
        elif self._state is AssistantState.THINKING:
            self._draw_thinking(painter, cx, cy, base, color)
        elif self._state is AssistantState.SPEAKING:
            self._draw_speaking(painter, cx, cy, base, color, reactive)
        elif self._state is AssistantState.ERROR:
            self._draw_error(painter, cx, cy, base, color, breath_wave)

        if self._show_text:
            painter.setPen(QColor("#E8EEF7"))
            font = painter.font()
            font.setPointSize(9)
            font.setBold(True)
            painter.setFont(font)
            text_rect = QRectF(0, cy + base + 12, rect.width(), 20)
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignHCenter, self._fsm.status_text)

    def _draw_core_sphere(self, painter: QPainter, cx: float, cy: float, r: float, primary: QColor, secondary: QColor) -> None:
        sphere = QRadialGradient(QPointF(cx - r * 0.28, cy - r * 0.28), r * 1.35)
        sphere.setColorAt(0.0, QColor("#FFFFFF"))
        sphere.setColorAt(0.25, primary)
        sphere.setColorAt(0.8, secondary)
        sphere.setColorAt(1.0, QColor(secondary.red(), secondary.green(), secondary.blue(), 220))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(sphere)
        painter.drawEllipse(QPointF(cx, cy), r, r)

    def _draw_idle(self, painter: QPainter, cx: float, cy: float, base: float, color: QColor, breath: float) -> None:
        r = base * (0.78 + 0.08 * breath)
        self._draw_core_sphere(painter, cx, cy, r, color, QColor("#0E7490"))
        ring_pen = QPen(QColor(0, 245, 212, int(80 + 70 * breath)), 1.5)
        painter.setPen(ring_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        ring_r = base * (1.05 + 0.12 * breath)
        painter.drawEllipse(QPointF(cx, cy), ring_r, ring_r)

    def _draw_listening(self, painter: QPainter, cx: float, cy: float, base: float, color: QColor, reactive: float) -> None:
        # Dynamic sine-wave ripples around the orb
        phase_rad = math.radians(self._phase)
        for ring_idx, scale in enumerate((1.05, 1.28)):
            path = QPainterPath()
            steps = 64
            amp = base * (0.07 + 0.10 * reactive) * (1.0 if ring_idx == 0 else 0.7)
            freq = 6 + ring_idx * 2
            for i in range(steps + 1):
                theta = (2.0 * math.pi * i) / steps
                wobble = amp * math.sin(freq * theta + phase_rad * (1 if ring_idx == 0 else -1))
                rr = base * scale + wobble
                px = cx + rr * math.cos(theta)
                py = cy + rr * math.sin(theta)
                if i == 0:
                    path.moveTo(px, py)
                else:
                    path.lineTo(px, py)
            alpha = 190 if ring_idx == 0 else 100
            painter.setPen(QPen(QColor(color.red(), color.green(), color.blue(), alpha), 2.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)

        self._draw_core_sphere(painter, cx, cy, base * (0.75 + 0.1 * reactive), color, QColor("#0284C7"))

    def _draw_thinking(self, painter: QPainter, cx: float, cy: float, base: float, color: QColor) -> None:
        self._draw_core_sphere(painter, cx, cy, base * 0.68, QColor("#A855F7"), color)
        # Dual rotating arcs + particle glows
        for idx, (arc_color, offset, span) in enumerate((("#7928CA", 0.0, 110), ("#00F5D4", 180.0, 90))):
            start_deg = self._phase + offset
            r = base * (1.02 + idx * 0.16)
            pen = QPen(QColor(arc_color), 3.0)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            rect = QRectF(cx - r, cy - r, r * 2, r * 2)
            painter.drawArc(rect, int(-start_deg * 16), int(-span * 16))

            # Orbiting particle at leading edge
            rad = math.radians(start_deg + span)
            px = cx + r * math.cos(rad)
            py = cy + r * math.sin(rad)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(arc_color))
            painter.drawEllipse(QPointF(px, py), 3.2, 3.2)

    def _draw_speaking(self, painter: QPainter, cx: float, cy: float, base: float, color: QColor, reactive: float) -> None:
        # Audio-reactive sine-wave voice rings
        phase_rad = math.radians(self._phase * 1.5)
        for idx in range(2):
            r = base * (0.98 + 0.24 * idx + 0.18 * reactive)
            alpha = int(200 - idx * 80)
            painter.setPen(QPen(QColor(16, 185, 129, alpha), 2.2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            path = QPainterPath()
            steps = 60
            for i in range(steps + 1):
                theta = (2.0 * math.pi * i) / steps
                ripple = base * (0.06 + 0.12 * reactive) * math.sin(5 * theta - phase_rad + idx)
                px = cx + (r + ripple) * math.cos(theta)
                py = cy + (r + ripple) * math.sin(theta)
                if i == 0:
                    path.moveTo(px, py)
                else:
                    path.lineTo(px, py)
            painter.drawPath(path)

        self._draw_core_sphere(painter, cx, cy, base * (0.76 + 0.12 * reactive), color, QColor("#047857"))

    def _draw_error(self, painter: QPainter, cx: float, cy: float, base: float, color: QColor, breath: float) -> None:
        self._draw_core_sphere(painter, cx, cy, base * (0.76 + 0.08 * breath), color, QColor("#991B1B"))
        ring_r = base * (1.05 + 0.18 * breath)
        painter.setPen(QPen(QColor(239, 68, 68, int(190 - 90 * breath)), 2.5))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QPointF(cx, cy), ring_r, ring_r)
